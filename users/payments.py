import datetime
import hashlib
import hmac
import uuid
from decimal import Decimal, ROUND_HALF_UP

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from master.models import SubscriptionPlan
from users.models import CreditTransactionLedger, Subscription, Transaction


class PaymentError(Exception):
    """Base exception for payment processing errors."""


class PaymentConfigurationError(PaymentError):
    """Raised when Razorpay API credentials are not configured."""


class PaymentSignatureError(PaymentError):
    """Raised when a Razorpay checkout or webhook signature is invalid."""


class PaymentOrderNotFoundError(PaymentError):
    """Raised when a Razorpay order cannot be matched to a local transaction."""


def is_razorpay_configured():
    return bool(
        getattr(settings, 'RAZORPAY_KEY_ID', '').strip()
        and getattr(settings, 'RAZORPAY_KEY_SECRET', '').strip()
    )


def get_razorpay_client():
    key_id = getattr(settings, 'RAZORPAY_KEY_ID', '').strip()
    key_secret = getattr(settings, 'RAZORPAY_KEY_SECRET', '').strip()
    if not key_id or not key_secret:
        raise PaymentConfigurationError(
            "Razorpay is not configured yet. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in your environment."
        )
    import razorpay
    return razorpay.Client(auth=(key_id, key_secret))


def amount_to_paise(amount):
    return int((Decimal(str(amount)) * Decimal('100')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))


def create_razorpay_order(profile, plan, payment_source='razorpay_web'):
    """
    Create a server-priced Razorpay order and a pending local Transaction.
    Always computes order amount from SubscriptionPlan.price (never client input).
    """
    if plan.price <= 0:
        raise PaymentError("Free plans do not require a Razorpay order.")

    client = get_razorpay_client()
    currency = getattr(settings, 'RAZORPAY_CURRENCY', 'INR') or 'INR'
    amount_paise = amount_to_paise(plan.price)
    receipt = f"sf_{plan.id}_{profile.id}_{uuid.uuid4().hex[:8]}"

    order_payload = {
        'amount': amount_paise,
        'currency': currency,
        'receipt': receipt[:40],
        'notes': {
            'plan_id': str(plan.id),
            'plan_name': plan.name,
            'plan_type': plan.plan_type,
            'credits': str(plan.credits),
            'profile_id': str(profile.id),
            'source': payment_source,
        },
    }

    try:
        order = client.order.create(data=order_payload)
    except Exception as exc:
        raise PaymentError(f"Could not create Razorpay order: {exc}") from exc

    order_id = order.get('id')
    if not order_id:
        raise PaymentError("Razorpay did not return a valid order ID.")

    tx_type = 'flex_recharge' if plan.plan_type == 'flex_recharge' else 'subscription'
    tx = Transaction.objects.create(
        profile=profile,
        plan=plan,
        plan_name=plan.name,
        transaction_type=tx_type,
        amount=plan.price,
        credits_granted=plan.credits,
        status='pending',
        payment_method=payment_source,
        razorpay_order_id=order_id,
    )

    user = profile.user
    full_name = user.get_full_name() or user.username or ''
    return {
        'transaction': tx,
        'order_id': order_id,
        'amount': amount_paise,
        'amount_rupees': float(plan.price),
        'currency': currency,
        'key_id': getattr(settings, 'RAZORPAY_KEY_ID', '').strip(),
        'plan': {
            'id': plan.id,
            'name': plan.name,
            'plan_type': plan.plan_type,
            'credits': plan.credits,
            'duration_days': plan.duration_days,
            'price': float(plan.price),
        },
        'prefill': {
            'name': full_name,
            'email': user.email or '',
            'contact': profile.mobile_number or '',
        },
    }


def verify_checkout_signature(order_id, payment_id, signature):
    key_secret = getattr(settings, 'RAZORPAY_KEY_SECRET', '').strip()
    if not key_secret:
        raise PaymentConfigurationError(
            "Razorpay secret key is not configured on the server."
        )
    if not (order_id and payment_id and signature):
        raise PaymentSignatureError("Missing Razorpay order ID, payment ID, or signature.")

    message = f"{order_id}|{payment_id}".encode('utf-8')
    expected = hmac.new(key_secret.encode('utf-8'), message, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(signature).strip()):
        raise PaymentSignatureError("Invalid Razorpay payment signature.")
    return True


def verify_webhook_signature(raw_body, received_signature):
    webhook_secret = getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '').strip()
    if not webhook_secret:
        raise PaymentConfigurationError("Razorpay webhook secret is not configured on the server.")
    if not received_signature:
        raise PaymentSignatureError("Missing X-Razorpay-Signature header.")

    if isinstance(raw_body, str):
        raw_body = raw_body.encode('utf-8')
    expected = hmac.new(webhook_secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, str(received_signature).strip()):
        raise PaymentSignatureError("Invalid Razorpay webhook signature.")
    return True


def fulfill_transaction_atomic(razorpay_order_id, razorpay_payment_id, signature='', payment_method='razorpay'):
    """
    Atomically and idempotently fulfill a paid Razorpay transaction.
    Returns (tx, subscription, newly_fulfilled).
    Safe to call from both client verify callback and Razorpay webhook.
    """
    if not razorpay_order_id:
        raise PaymentOrderNotFoundError("Missing Razorpay order ID.")

    with transaction.atomic():
        try:
            tx = (
                Transaction.objects.select_for_update()
                .select_related('plan', 'profile__user')
                .get(razorpay_order_id=razorpay_order_id)
            )
        except Transaction.DoesNotExist as exc:
            raise PaymentOrderNotFoundError("No transaction found for this Razorpay order.") from exc

        sub, _ = Subscription.objects.select_for_update().get_or_create(profile=tx.profile)

        # Idempotency guard: already completed orders must never double-credit
        if tx.status == 'completed':
            return tx, sub, False

        plan = tx.plan
        if plan is None:
            plan = SubscriptionPlan.objects.filter(name=tx.plan_name).first()

        credits_to_add = tx.credits_granted or (plan.credits if plan else 0)
        is_flex = (
            tx.transaction_type == 'flex_recharge'
            or (plan is not None and plan.plan_type == 'flex_recharge')
        )
        now = timezone.now()

        if is_flex:
            sub.flex_credits_available = (sub.flex_credits_available or 0) + credits_to_add
            sub.save(update_fields=['flex_credits_available', 'updated_at'])
            balance_after = sub.flex_credits_available
            reason = f"Razorpay flex recharge: {tx.plan_name}"
        else:
            duration_days = plan.duration_days if plan else 30
            sub.plan_name = tx.plan_name
            sub.credits_available = (sub.credits_available or 0) + credits_to_add
            if duration_days > 0:
                if sub.end_date and sub.end_date > now:
                    sub.end_date = sub.end_date + datetime.timedelta(days=duration_days)
                else:
                    sub.end_date = now + datetime.timedelta(days=duration_days)
            sub.is_active = True
            sub.save()
            balance_after = sub.credits_available
            reason = f"Razorpay subscription: {tx.plan_name}"

        tx.status = 'completed'
        if razorpay_payment_id:
            tx.razorpay_payment_id = razorpay_payment_id
        if signature:
            tx.razorpay_signature = signature
        if payment_method:
            tx.payment_method = payment_method
        tx.credits_granted = credits_to_add
        tx.failure_reason = ''
        tx.paid_at = now
        tx.save(update_fields=[
            'status',
            'razorpay_payment_id',
            'razorpay_signature',
            'payment_method',
            'credits_granted',
            'failure_reason',
            'paid_at',
        ])

        CreditTransactionLedger.objects.create(
            user=tx.profile.user,
            admin_actor=None,
            amount_delta=credits_to_add,
            balance_after=balance_after,
            reason=reason,
            ticket_id=razorpay_payment_id or razorpay_order_id,
        )

        return tx, sub, True


def mark_transaction_failed(razorpay_order_id, reason='', razorpay_payment_id=''):
    """Mark a pending transaction as failed without touching completed orders."""
    if not razorpay_order_id:
        return None
    with transaction.atomic():
        tx = Transaction.objects.select_for_update().filter(razorpay_order_id=razorpay_order_id).first()
        if not tx or tx.status == 'completed':
            return tx
        tx.status = 'failed'
        tx.failure_reason = (reason or 'Payment cancelled or failed')[:255]
        if razorpay_payment_id and not tx.razorpay_payment_id:
            tx.razorpay_payment_id = razorpay_payment_id
        tx.save(update_fields=['status', 'failure_reason', 'razorpay_payment_id'])
        return tx
