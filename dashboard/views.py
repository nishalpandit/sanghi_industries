import csv
import json
import calendar
from datetime import datetime, timedelta

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login as auth_login, logout as auth_logout
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Sum, Count, Q
from django.db.models.functions import TruncDay
from django.http import JsonResponse, StreamingHttpResponse
from django.utils import timezone
from django.utils.timezone import make_aware

from users.models import Transaction, Subscription, Profile, GeneratedPoster, CreditTransactionLedger
from master.models import Template, BusinessCategory, BusinessType, SubscriptionPlan
from dashboard.models import UserSession, AnalyticsEvent
from .permissions import (
    role_required,
    get_user_role,
    ROLE_SUPERADMIN,
    ROLE_SUPPORT_LEAD,
    ROLE_CONTENT_MANAGER,
)

# Backwards compatibility alias for any lingering references
superuser_required = role_required([ROLE_SUPERADMIN])


def terminate_user_sessions(user):
    """
    Terminates all active django sessions for the given user immediately.
    """
    from django.contrib.sessions.models import Session
    now = timezone.now()
    for s in Session.objects.filter(expire_date__gte=now):
        try:
            data = s.get_decoded()
            if data.get('_auth_user_id') == str(user.id):
                s.delete()
        except Exception:
            pass


class Echo:
    """An object that implements just the write method of the file-like interface."""
    def write(self, value):
        return value


def stream_users_csv(profiles_qs):
    """Generates streamed CSV rows for users."""
    pseudo_buffer = Echo()
    writer = csv.writer(pseudo_buffer)

    headers = [
        'Account ID',
        'Username',
        'First Name',
        'Last Name',
        'Email',
        'Mobile Number',
        'Business Name',
        'Business Category',
        'Plan Name',
        'Plan Expiry',
        'Normal Credits Available',
        'Flex Credits Available',
        'Posters Generated',
        'Brand Kits',
        'Account Status',
        'Registration Date',
        'Last Login',
        'Admin Notes',
    ]
    yield writer.writerow(headers)

    for p in profiles_qs.iterator(chunk_size=200):
        sub = getattr(p, 'subscription', None)
        if sub:
            sub.expire_if_needed()
        status_label = 'Suspended' if not p.user.is_active else ('Deleted' if p.is_deleted else 'Active')
        row = [
            f"USR-{p.id:04d}",
            p.user.username,
            p.user.first_name,
            p.user.last_name,
            p.user.email,
            p.mobile_number,
            p.business_name or '',
            p.business_category.name if p.business_category else '',
            sub.plan_name if sub else 'Free',
            sub.end_date.strftime('%d %b %Y, %I:%M %p') if (sub and sub.end_date) else 'No Expiry',
            sub.effective_credits_available if sub else 0,
            sub.flex_credits_available if sub else 0,
            getattr(p, 'posters_count', 0),
            getattr(p, 'kits_count', 0),
            status_label,
            p.created_at.strftime('%d %b %Y, %I:%M %p') if p.created_at else '',
            p.user.last_login.strftime('%d %b %Y, %I:%M %p') if p.user.last_login else 'Never',
            p.admin_notes or '',
        ]
        yield writer.writerow(row)


def get_monthly_chart_data():
    labels = []
    new_users_data = []
    active_users_data = []
    revenue_data = []

    now = timezone.now()
    months_list = []
    for i in range(5, -1, -1):
        m = now.month - i
        y = now.year
        while m <= 0:
            m += 12
            y -= 1
        months_list.append((y, m))

    for y, m in months_list:
        month_name = calendar.month_abbr[m]
        labels.append(month_name)

        start_date = make_aware(datetime(y, m, 1))
        next_m = m + 1
        next_y = y
        if next_m > 12:
            next_m = 1
            next_y += 1
        end_date = make_aware(datetime(next_y, next_m, 1))

        new_users = Profile.objects.filter(created_at__gte=start_date, created_at__lt=end_date, is_deleted=False).count()
        new_users_data.append(new_users)

        active_users = Profile.objects.filter(created_at__lt=end_date, is_deleted=False, user__is_active=True).count()
        active_users_data.append(active_users)

        revenue_dict = Transaction.objects.filter(
            status='completed',
            created_at__gte=start_date,
            created_at__lt=end_date
        ).aggregate(total=Sum('amount'))
        revenue_data.append(float(revenue_dict['total'] or 0))

    return {
        'labels': labels,
        'new_users': new_users_data,
        'active_users': active_users_data,
        'revenue': revenue_data,
    }


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD, ROLE_CONTENT_MANAGER])
def dashboard(request):
    chart_data = get_monthly_chart_data()

    now = timezone.now()
    thirty_days_ago = now - timedelta(days=30)
    one_day_ago = now - timedelta(days=1)
    start_of_month = make_aware(datetime(now.year, now.month, 1))

    total_users = Profile.objects.filter(is_deleted=False).count()

    # Active Users: DAU and MAU
    dau = UserSession.objects.filter(start_time__gte=one_day_ago).aggregate(c=Count('user', distinct=True))['c'] or 0
    mau = UserSession.objects.filter(start_time__gte=thirty_days_ago).aggregate(c=Count('user', distinct=True))['c'] or 0

    # Total lifetime revenue and current month MRR
    total_revenue_dict = Transaction.objects.filter(status='completed').aggregate(total=Sum('amount'))
    total_revenue = total_revenue_dict['total'] or 0

    mrr_dict = Transaction.objects.filter(status='completed', created_at__gte=start_of_month).aggregate(total=Sum('amount'))
    mrr = mrr_dict['total'] or 0

    active_subscriptions = Subscription.objects.filter(is_active=True, profile__is_deleted=False, end_date__gt=now).count()
    total_posters = GeneratedPoster.objects.filter(profile__is_deleted=False).count()

    top_templates = Template.objects.filter(status='published').order_by('-usage_count')[:5]

    context = {
        'total_users': total_users,
        'dau': dau,
        'mau': mau,
        'chart_data_json': json.dumps(chart_data),
        'total_revenue': total_revenue,
        'mrr': mrr,
        'total_posters': total_posters,
        'active_subscriptions': active_subscriptions,
        'top_templates': top_templates,
    }
    return render(request, 'dashboard/pages/dashboard.html', context)


def login(request):
    if request.method == 'POST':
        u = request.POST.get('username')
        p = request.POST.get('password')
        user = authenticate(request, username=u, password=p)
        if user is not None and (user.is_superuser or user.is_staff or get_user_role(user) is not None):
            auth_login(request, user)
            return redirect('dashboard')
        else:
            return render(request, 'dashboard/pages/login.html', {'error': 'Invalid administrative credentials or insufficient access rights.'})
    return render(request, 'dashboard/pages/login.html')


def logout_view(request):
    auth_logout(request)
    return redirect('login')


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def users(request):
    from django.contrib import messages

    if request.method == 'POST':
        first_name = request.POST.get('first_name', '').strip()
        last_name = request.POST.get('last_name', '').strip()
        email = request.POST.get('email', '').strip()
        mobile_number = request.POST.get('mobile_number', '').strip()
        date_of_birth = request.POST.get('date_of_birth', '') or None
        business_name = request.POST.get('business_name', '').strip()
        business_category_id = request.POST.get('business_category', '')
        business_type_ids = request.POST.getlist('business_type')
        password = request.POST.get('password', '').strip()
        subscription_plan_name = request.POST.get('subscription_plan', '').strip()
        admin_notes = request.POST.get('admin_notes', '').strip()
        profile_id = request.POST.get('profile_id', '').strip()

        if profile_id:
            # Update existing user
            profile = Profile.objects.filter(id=profile_id, is_deleted=False).first()
            if profile:
                user = profile.user
                user.first_name = first_name
                user.last_name = last_name
                user.email = email
                if password:
                    user.set_password(password)
                user.save()

                profile.mobile_number = mobile_number
                profile.date_of_birth = date_of_birth
                profile.business_name = business_name
                profile.admin_notes = admin_notes

                business_category = None
                if business_category_id:
                    business_category = BusinessCategory.objects.filter(id=business_category_id).first()
                profile.business_category = business_category
                profile.save()

                if business_type_ids:
                    profile.business_types.set(business_type_ids)
                else:
                    profile.business_types.clear()

                if subscription_plan_name:
                    subscription, _ = Subscription.objects.get_or_create(profile=profile)
                    if subscription.plan_name != subscription_plan_name:
                        old_plan = subscription.plan_name
                        subscription.plan_name = subscription_plan_name
                        plan = SubscriptionPlan.objects.filter(name=subscription_plan_name).first()
                        if plan:
                            subscription.credits_available = plan.credits
                            if plan.duration_days > 0:
                                subscription.end_date = timezone.now() + timedelta(days=plan.duration_days)
                            else:
                                subscription.end_date = None
                            Transaction.objects.create(
                                profile=profile,
                                plan_name=plan.name,
                                transaction_type='upgrade' if old_plan and old_plan.lower() != 'free' else 'subscription',
                                amount=plan.price,
                                status='completed',
                                payment_method='admin_manual'
                            )
                        subscription.save()

                messages.success(request, f'User {profile.mobile_number} updated successfully!')
            else:
                messages.error(request, 'User record not found.')
        elif mobile_number and not Profile.objects.filter(mobile_number=mobile_number).exists():
            # Create user
            username = mobile_number
            user = User.objects.create_user(
                username=username,
                email=email,
                password=password or None,
                first_name=first_name,
                last_name=last_name
            )
            if not password:
                user.set_unusable_password()
                user.save()

            business_category = None
            if business_category_id:
                business_category = BusinessCategory.objects.filter(id=business_category_id).first()

            profile = Profile.objects.create(
                user=user,
                mobile_number=mobile_number,
                date_of_birth=date_of_birth,
                business_name=business_name,
                business_category=business_category,
                admin_notes=admin_notes,
            )

            if business_type_ids:
                profile.business_types.set(business_type_ids)

            if subscription_plan_name:
                subscription, _ = Subscription.objects.get_or_create(profile=profile)
                subscription.plan_name = subscription_plan_name
                plan = SubscriptionPlan.objects.filter(name=subscription_plan_name).first()
                if plan:
                    subscription.credits_available = plan.credits
                    if plan.duration_days > 0:
                        subscription.end_date = timezone.now() + timedelta(days=plan.duration_days)
                    else:
                        subscription.end_date = None
                    Transaction.objects.create(
                        profile=profile,
                        plan_name=plan.name,
                        transaction_type='subscription',
                        amount=plan.price,
                        status='completed',
                        payment_method='admin_manual'
                    )
                subscription.save()

            messages.success(request, f'User {mobile_number} created successfully!')
        else:
            messages.error(request, 'User with this mobile number already exists or invalid data.')

        return redirect('users')

    # Query profiles excluding soft-deleted
    profiles_qs = Profile.objects.filter(is_deleted=False).select_related(
        'user', 'business_category', 'subscription'
    ).prefetch_related('business_types')

    # Dynamic search
    search_query = request.GET.get('search', '').strip()
    if search_query:
        profiles_qs = profiles_qs.filter(
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__email__icontains=search_query) |
            Q(mobile_number__icontains=search_query) |
            Q(business_name__icontains=search_query)
        )

    # Status filter
    status_filter = request.GET.get('status', '').strip().lower()
    if status_filter == 'active':
        profiles_qs = profiles_qs.filter(user__is_active=True)
    elif status_filter == 'suspended':
        profiles_qs = profiles_qs.filter(user__is_active=False)

    # Plan filter
    plan_filter = request.GET.get('plan', '').strip()
    if plan_filter:
        profiles_qs = profiles_qs.filter(subscription__plan_name=plan_filter)

    # Credits filter
    credits_filter = request.GET.get('credits', '').strip().lower()
    if credits_filter == 'zero':
        profiles_qs = profiles_qs.filter(subscription__credits_available=0)
    elif credits_filter == 'low':
        profiles_qs = profiles_qs.filter(subscription__credits_available__gt=0, subscription__credits_available__lte=10)
    elif credits_filter == 'unlimited':
        profiles_qs = profiles_qs.filter(subscription__credits_available__gt=50)

    # Metrics annotation
    profiles_qs = profiles_qs.annotate(
        posters_count=Count('generated_posters', distinct=True),
        kits_count=Count('brand_kits', distinct=True),
    ).order_by('-created_at')

    # Clear expired normal credits so KPI & table reflect real usable balances
    for exp_sub in Subscription.objects.filter(
        profile__is_deleted=False,
        end_date__lte=timezone.now(),
        credits_available__gt=0,
    ).select_related('profile__user'):
        exp_sub.expire_if_needed()

    # Executive KPI Strip (unfiltered platform aggregates)
    base_customers = Profile.objects.filter(is_deleted=False)
    kpi_total_customers = base_customers.count()
    kpi_active_accounts = base_customers.filter(user__is_active=True).count()
    kpi_suspended_accounts = base_customers.filter(user__is_active=False).count()
    kpi_wallet_credits = Subscription.objects.filter(profile__is_deleted=False).aggregate(total=Sum('credits_available'))['total'] or 0
    kpi_flex_credits = Subscription.objects.filter(profile__is_deleted=False).aggregate(total=Sum('flex_credits_available'))['total'] or 0
    kpi_lifetime_posters = GeneratedPoster.objects.filter(profile__is_deleted=False).count()

    paginator = Paginator(profiles_qs, 20)
    page_number = request.GET.get('page', 1)
    profiles = paginator.get_page(page_number)

    categories = BusinessCategory.objects.filter(is_active=True)
    business_types = BusinessType.objects.filter(is_active=True)
    subscription_plans = SubscriptionPlan.objects.filter(is_active=True)

    profiles_dict = {}
    for p in profiles:
        sub = getattr(p, 'subscription', None)
        avatar_url = p.profile_picture.url if p.profile_picture else f"https://ui-avatars.com/api/?name={p.user.first_name or p.user.username or 'U'}&background=6366F1&color=fff&size=256&bold=true"
        profiles_dict[str(p.id)] = {
            'id': str(p.id),
            'account_id': f"USR-{p.id:04d}",
            'first_name': p.user.first_name or '',
            'last_name': p.user.last_name or '',
            'email': p.user.email or '',
            'mobile_number': p.mobile_number or '',
            'business_name': p.business_name or '',
            'business_category': str(p.business_category.id) if p.business_category else '',
            'business_category_name': p.business_category.name if p.business_category else 'Unassigned',
            'plan': sub.plan_name if sub else 'Free',
            'credits': sub.effective_credits_available if sub else 0,
            'flex_credits': sub.flex_credits_available if sub else 0,
            'is_active': p.user.is_active,
            'posters_count': getattr(p, 'posters_count', 0),
            'kits_count': getattr(p, 'kits_count', 0),
            'created_at': p.created_at.strftime('%d %b %Y, %I:%M %p') if p.created_at else '',
            'last_login': p.user.last_login.strftime('%d %b %Y, %I:%M %p') if p.user.last_login else 'Never',
            'admin_notes': p.admin_notes or '',
            'avatar': avatar_url,
        }

    context = {
        'profiles': profiles,
        'page_obj': profiles,
        'profiles_json': json.dumps(profiles_dict),
        'total_users': kpi_total_customers,
        'active_users': kpi_active_accounts,
        'suspended_users': kpi_suspended_accounts,
        'kpi_wallet_credits': kpi_wallet_credits,
        'kpi_flex_credits': kpi_flex_credits,
        'kpi_lifetime_posters': kpi_lifetime_posters,
        'categories': categories,
        'business_types': business_types,
        'subscription_plans': subscription_plans,
        'current_search': search_query,
        'current_status': status_filter,
        'current_plan': plan_filter,
        'current_credits': credits_filter,
    }
    return render(request, 'dashboard/pages/users.html', context)


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def parse_request_payload(request):
    """Safely extracts dictionary from JSON body or request.POST."""
    if request.content_type == 'application/json' or (request.body and request.body.strip().startswith(b'{')):
        try:
            return json.loads(request.body.decode('utf-8'))
        except Exception:
            pass
    return request.POST


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def user_adjust_credits(request, profile_id):
    """
    POST /admin-dashboard/users/<int:profile_id>/adjust-credits/
    Atomically modifies user wallet balance and writes an immutable audit record to CreditTransactionLedger.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'HTTP POST required.'}, status=405)

    profile = get_object_or_404(Profile, id=profile_id, is_deleted=False)
    payload = parse_request_payload(request)
    try:
        raw_delta = payload.get('amount_delta', payload.get('delta', 0))
        amount_delta = int(raw_delta)
    except (ValueError, TypeError):
        return JsonResponse({'success': False, 'message': 'Invalid amount delta format.'}, status=400)

    wallet_type = str(payload.get('wallet_type', 'normal')).strip().lower()
    if wallet_type not in {'normal', 'flex'}:
        return JsonResponse({'success': False, 'message': 'Invalid wallet type. Choose normal or flex.'}, status=400)

    reason = str(payload.get('reason', '')).strip()
    ticket_id = str(payload.get('ticket_id', '')).strip()
    if not reason:
        return JsonResponse({'success': False, 'message': 'A reason is strictly required for credit adjustments.'}, status=400)

    with transaction.atomic():
        sub, _ = Subscription.objects.select_for_update().get_or_create(profile=profile)
        if wallet_type == 'flex':
            current_bal = sub.flex_credits_available or 0
            new_balance = max(0, current_bal + amount_delta)
            sub.flex_credits_available = new_balance
            sub.save(update_fields=['flex_credits_available', 'updated_at'])
            ledger_reason = f"[FLEX] {reason}"
            label = "Flex credits"
        else:
            current_bal = sub.credits_available or 0
            new_balance = max(0, current_bal + amount_delta)
            sub.credits_available = new_balance
            sub.save(update_fields=['credits_available', 'updated_at'])
            ledger_reason = f"[NORMAL] {reason}"
            label = "Normal credits"

        CreditTransactionLedger.objects.create(
            user=profile.user,
            admin_actor=request.user,
            amount_delta=amount_delta,
            balance_after=new_balance,
            reason=ledger_reason,
            ticket_id=ticket_id or f"ADJ-{wallet_type.upper()}-{profile.id}-{int(timezone.now().timestamp())}",
        )

    return JsonResponse({
        'success': True,
        'message': f'{label} adjusted by {amount_delta:+d}. New {wallet_type} balance: {new_balance}',
        'wallet_type': wallet_type,
        'credits_available': sub.credits_available,
        'flex_credits_available': sub.flex_credits_available,
        'profile_id': profile.id,
    })


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def user_toggle_suspend(request, profile_id):
    """
    POST /admin-dashboard/users/<int:profile_id>/toggle-suspend/
    Toggles is_active on User model, updates suspended_at on Profile,
    and immediately revokes all active sessions for the user.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'HTTP POST required.'}, status=405)

    profile = get_object_or_404(Profile, id=profile_id, is_deleted=False)
    user = profile.user

    if user.is_superuser:
        return JsonResponse({'success': False, 'message': 'Super Administrator accounts cannot be suspended.'}, status=403)

    user.is_active = not user.is_active
    user.save(update_fields=['is_active'])

    profile.suspended_at = timezone.now() if not user.is_active else None
    profile.save(update_fields=['suspended_at'])

    if not user.is_active:
        terminate_user_sessions(user)
        action_text = "suspended"
    else:
        action_text = "unsuspended"

    return JsonResponse({
        'success': True,
        'message': f'Account {profile.mobile_number} has been {action_text}.',
        'is_active': user.is_active,
        'status_text': 'Active' if user.is_active else 'Suspended',
        'profile_id': profile.id,
    })


@role_required([ROLE_SUPERADMIN])
def user_delete(request, profile_id):
    """
    POST /admin-dashboard/users/<int:profile_id>/delete/
    Soft-deletes a user with two-step confirmation (matches customer phone number).
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'message': 'HTTP POST required.'}, status=405)

    profile = get_object_or_404(Profile, id=profile_id, is_deleted=False)
    user = profile.user

    if user.is_superuser:
        return JsonResponse({'success': False, 'message': 'Super Administrator accounts cannot be deleted.'}, status=403)

    payload = parse_request_payload(request)
    confirmation = str(payload.get('confirmation', payload.get('confirm_identifier', ''))).strip()
    expected = profile.mobile_number.strip()
    if confirmation and confirmation != expected and confirmation != user.username:
        return JsonResponse({
            'success': False,
            'message': f'Confirmation mismatch. You entered "{confirmation}".'
        }, status=400)

    profile.is_deleted = True
    profile.deleted_at = timezone.now()
    profile.save(update_fields=['is_deleted', 'deleted_at'])

    user.is_active = False
    user.save(update_fields=['is_active'])

    terminate_user_sessions(user)

    return JsonResponse({
        'success': True,
        'message': f'Customer account {profile.mobile_number} was safely soft-deleted.',
        'profile_id': profile.id,
    })


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def users_export_csv(request):
    """
    GET /admin-dashboard/users/export/
    Streams a genuine CSV of the active filtered dataset.
    """
    profiles_qs = Profile.objects.filter(is_deleted=False).select_related(
        'user', 'business_category', 'subscription'
    ).prefetch_related('business_types')

    search_query = request.GET.get('search', '').strip()
    if search_query:
        profiles_qs = profiles_qs.filter(
            Q(user__first_name__icontains=search_query) |
            Q(user__last_name__icontains=search_query) |
            Q(user__email__icontains=search_query) |
            Q(mobile_number__icontains=search_query) |
            Q(business_name__icontains=search_query)
        )

    status_filter = request.GET.get('status', '').strip().lower()
    if status_filter == 'active':
        profiles_qs = profiles_qs.filter(user__is_active=True)
    elif status_filter == 'suspended':
        profiles_qs = profiles_qs.filter(user__is_active=False)

    plan_filter = request.GET.get('plan', '').strip()
    if plan_filter:
        profiles_qs = profiles_qs.filter(subscription__plan_name=plan_filter)

    credits_filter = request.GET.get('credits', '').strip().lower()
    if credits_filter == 'zero':
        profiles_qs = profiles_qs.filter(subscription__credits_available=0)
    elif credits_filter == 'low':
        profiles_qs = profiles_qs.filter(subscription__credits_available__gt=0, subscription__credits_available__lte=10)
    elif credits_filter == 'unlimited':
        profiles_qs = profiles_qs.filter(subscription__credits_available__gt=50)

    profiles_qs = profiles_qs.annotate(
        posters_count=Count('generated_posters', distinct=True),
        kits_count=Count('brand_kits', distinct=True),
    ).order_by('-created_at')

    response = StreamingHttpResponse(
        stream_users_csv(profiles_qs),
        content_type='text/csv; charset=utf-8'
    )
    timestamp = timezone.now().strftime('%Y%m%d_%H%M%S')
    response['Content-Disposition'] = f'attachment; filename="smartflex_users_{timestamp}.csv"'
    return response


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def api_analytics_data(request):
    """
    GET /admin-dashboard/api/analytics/?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD
    Returns JSON aggregates for Chart.js 4.4.0.
    """
    from master.models import TemplateCategory

    now = timezone.now()
    start_date_str = request.GET.get('start_date', '').strip()
    end_date_str = request.GET.get('end_date', '').strip()

    if start_date_str and end_date_str:
        try:
            start_date = make_aware(datetime.strptime(start_date_str, '%Y-%m-%d'))
            end_date = make_aware(datetime.strptime(end_date_str, '%Y-%m-%d')) + timedelta(days=1)
        except ValueError:
            start_date = now - timedelta(days=30)
            end_date = now
    else:
        start_date = now - timedelta(days=30)
        end_date = now

    # 1. Timeline: Daily Posters vs Signups
    posters_daily = GeneratedPoster.objects.filter(
        created_at__gte=start_date, created_at__lt=end_date, profile__is_deleted=False
    ).annotate(day=TruncDay('created_at')).values('day').annotate(count=Count('id')).order_by('day')
    posters_map = {item['day'].strftime('%Y-%m-%d'): item['count'] for item in posters_daily}

    signups_daily = Profile.objects.filter(
        created_at__gte=start_date, created_at__lt=end_date, is_deleted=False
    ).annotate(day=TruncDay('created_at')).values('day').annotate(count=Count('id')).order_by('day')
    signups_map = {item['day'].strftime('%Y-%m-%d'): item['count'] for item in signups_daily}

    date_labels = []
    posters_series = []
    signups_series = []
    curr = start_date
    while curr < end_date:
        d_str = curr.strftime('%Y-%m-%d')
        label = curr.strftime('%d %b')
        date_labels.append(label)
        posters_series.append(posters_map.get(d_str, 0))
        signups_series.append(signups_map.get(d_str, 0))
        curr += timedelta(days=1)

    # 2. Plan Distribution (strictly active subscriptions)
    active_subs = Subscription.objects.filter(
        is_active=True, end_date__gt=now, profile__is_deleted=False
    ).values('plan_name').annotate(count=Count('id')).order_by('-count')
    plan_labels = [s['plan_name'] for s in active_subs]
    plan_counts = [s['count'] for s in active_subs]

    # 3. Revenue / Transactions
    revenue_daily = Transaction.objects.filter(
        status='completed', created_at__gte=start_date, created_at__lt=end_date
    ).annotate(day=TruncDay('created_at')).values('day').annotate(
        total=Sum('amount'), count=Count('id')
    ).order_by('day')
    revenue_map = {item['day'].strftime('%Y-%m-%d'): float(item['total'] or 0) for item in revenue_daily}
    revenue_series = []
    curr = start_date
    while curr < end_date:
        d_str = curr.strftime('%Y-%m-%d')
        revenue_series.append(revenue_map.get(d_str, 0.0))
        curr += timedelta(days=1)

    # 4. Category Popularity (Top 10)
    top_categories = TemplateCategory.objects.filter(parent_category__isnull=True).annotate(
        usage=Count('templates')
    ).order_by('-usage')[:10]
    cat_labels = [c.name for c in top_categories]
    cat_counts = [c.usage for c in top_categories]

    return JsonResponse({
        'success': True,
        'date_labels': date_labels,
        'posters_series': posters_series,
        'signups_series': signups_series,
        'plan_labels': plan_labels,
        'plan_counts': plan_counts,
        'revenue_series': revenue_series,
        'cat_labels': cat_labels,
        'cat_counts': cat_counts,
    })


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def brand_kits(request):
    from users.models import Profile, BrandKit
    from django.db.models import Count
    from django.utils import timezone
    from datetime import timedelta
    
    profiles_qs = Profile.objects.filter(brand_kits__isnull=False).annotate(
        kit_count=Count('brand_kits')
    ).select_related('user').prefetch_related('brand_kits').distinct().order_by('-created_at')
    
    paginator = Paginator(profiles_qs, 20)
    page_number = request.GET.get('page', 1)
    profiles = paginator.get_page(page_number)
    
    now = timezone.now()
    thirty_days_ago = now - timedelta(days=30)
    
    total_kits = BrandKit.objects.count()
    users_with_kits = Profile.objects.filter(brand_kits__isnull=False).distinct().count()
    kits_this_month = BrandKit.objects.filter(created_at__gte=thirty_days_ago).count()

    import json
    kits_data = {}
    for p in profiles:
        kits_data[str(p.id)] = [
            {
                'name': k.name or '',
                'phone_number': k.phone_number or '',
                'email': k.email or '',
                'website': k.website or '',
                'colors': k.brand_colors if isinstance(k.brand_colors, list) else [],
                'logo_url': k.logo.url if k.logo else ''
            }
            for k in p.brand_kits.all()
        ]
    kits_json = json.dumps(kits_data)
    
    context = {
        'profiles': profiles,
        'page_obj': profiles,
        'total_kits': total_kits,
        'users_with_kits': users_with_kits,
        'kits_this_month': kits_this_month,
        'kits_json': kits_json,
    }
    return render(request, 'dashboard/pages/brand_kits.html', context)

@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def templates(request):
    from master.models import TemplateCategory, Template
    from django.db.models import Count
    from django.contrib import messages
    from django.shortcuts import redirect
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'create':
            name = request.POST.get('name')
            category_id = request.POST.get('category')
            description = request.POST.get('description', '')
            status = request.POST.get('status', 'published')
            file = request.FILES.get('file')
            
            category = None
            if category_id:
                category = TemplateCategory.objects.filter(id=category_id).first()
                
            if file and name:
                Template.objects.create(
                    name=name,
                    category=category,
                    description=description,
                    status=status,
                    file=file
                )
                messages.success(request, 'Template created successfully!')
            else:
                messages.error(request, 'Name and file are required to create a template.')
            return redirect('templates')
        
        elif action == 'toggle_active':
            category_id = request.POST.get('category_id')
            if category_id:
                cat = TemplateCategory.objects.filter(id=category_id).first()
                if cat:
                    cat.is_active = not cat.is_active
                    cat.save()
                    status_text = 'activated' if cat.is_active else 'deactivated'
                    messages.success(request, f'Category "{cat.name}" {status_text} successfully!')
            return redirect('templates')
    
    # parent_categories - show ALL (active + inactive), active first, then inactive last
    from django.db.models import Q
    from django.core.paginator import Paginator
    parent_categories_qs = list(TemplateCategory.objects.filter(parent_category__isnull=True).order_by('-is_active', '-created_at'))
    
    # Calculate subcategory count and template count for each parent (direct + subcategory templates)
    for cat in parent_categories_qs:
        sub_ids = list(TemplateCategory.objects.filter(parent_category=cat, is_active=True).values_list('id', flat=True))
        cat.subcategory_count = len(sub_ids)
        cat.template_count = Template.objects.filter(Q(category=cat) | Q(category_id__in=sub_ids)).count()
    
    # Pagination - 20 per page
    paginator = Paginator(parent_categories_qs, 20)
    page_number = request.GET.get('page', 1)
    parent_categories = paginator.get_page(page_number)
    
    # We need subcategories too to display inside the category details
    all_subcategories = TemplateCategory.objects.filter(parent_category__isnull=False, is_active=True).order_by('name')
    
    # categories is used for the form dropdown (should include all categories)
    categories = TemplateCategory.objects.filter(is_active=True).order_by('name')
    
    import json
    categories_json_data = {}
    for cat in parent_categories_qs:
        if not cat.is_active:
            continue
        subs = []
        for sub in all_subcategories:
            if sub.parent_category_id == cat.id:
                subs.append({
                    'id': sub.id,
                    'name': sub.name,
                    'image_url': sub.image.url if sub.image else ''
                })
        categories_json_data[cat.name] = {
            'id': cat.id,
            'name': cat.name,
            'image_url': cat.image.url if cat.image else '',
            'subcategories': subs
        }
    
    # Category stats
    total_categories = TemplateCategory.objects.filter(parent_category__isnull=True).count()
    active_categories = TemplateCategory.objects.filter(parent_category__isnull=True, is_active=True).count()
    inactive_categories = total_categories - active_categories
    
    templates_list = Template.objects.all()
    
    context = {
        'parent_categories': parent_categories,
        'categories': categories,
        'categories_json': json.dumps(categories_json_data),
        'templates': templates_list,
        'total_categories': total_categories,
        'active_categories': active_categories,
        'inactive_categories': inactive_categories,
    }
    return render(request, 'dashboard/pages/categories.html', context)


@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def category_templates(request, category_id):
    from master.models import Template, TemplateCategory
    from django.contrib import messages
    from django.shortcuts import get_object_or_404
    
    category = get_object_or_404(TemplateCategory, id=category_id)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'create' or action == 'edit':
            template_id = request.POST.get('template_id')
            name = request.POST.get('name')
            description = request.POST.get('description', '')
            status = request.POST.get('status', 'published')
            file = request.FILES.get('file')
                
            if template_id:
                # Edit
                template = Template.objects.filter(id=template_id).first()
                if template:
                    template.name = name
                    template.category = category
                    template.description = description
                    template.status = status
                    if file:
                        template.file = file
                    template.save()
                    messages.success(request, 'Template updated successfully!')
            else:
                # Create
                if file and name:
                    Template.objects.create(
                        name=name,
                        category=category,
                        description=description,
                        status=status,
                        file=file
                    )
                    messages.success(request, 'Template created successfully!')
                else:
                    messages.error(request, 'Name and file are required to create a template.')
            return redirect('category_templates', category_id=category.id)
            
        elif action == 'delete':
            template_id = request.POST.get('template_id')
            Template.objects.filter(id=template_id).delete()
            messages.success(request, 'Template deleted successfully!')
            return redirect('category_templates', category_id=category.id)

    templates_qs = Template.objects.filter(category=category).order_by('-created_at')
    
    total_templates = templates_qs.count()
    published_templates = templates_qs.filter(status='published').count()
    draft_templates = templates_qs.filter(status='draft').count()
    total_usage = sum(t.usage_count for t in templates_qs)
    
    paginator = Paginator(templates_qs, 20)
    page_number = request.GET.get('page', 1)
    templates_list = paginator.get_page(page_number)
    
    context = {
        'category': category,
        'templates': templates_list,
        'page_obj': templates_list,
        'total_templates': total_templates,
        'published_templates': published_templates,
        'draft_templates': draft_templates,
        'total_usage': total_usage,
    }
    return render(request, 'dashboard/pages/category_templates.html', context)

@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def analytics(request):
    import json
    from datetime import datetime, timedelta
    from django.utils import timezone
    from django.db.models import Count, Avg
    from django.db.models.functions import TruncDay
    from dashboard.models import UserSession, AnalyticsEvent
    
    now = timezone.now()
    thirty_days_ago = now - timedelta(days=30)
    sixty_days_ago = now - timedelta(days=60)
    seven_days_ago = now - timedelta(days=7)
    
    # Base QuerySets excluding admins
    base_sessions = UserSession.objects.filter(user__is_staff=False, user__is_superuser=False)
    base_events = AnalyticsEvent.objects.filter(user__is_staff=False, user__is_superuser=False)

    # DAU Chart (Last 30 Days)
    dau_qs = base_sessions.filter(start_time__gte=thirty_days_ago).annotate(day=TruncDay('start_time')).values('day').annotate(users=Count('user', distinct=True)).order_by('day')
    dau_map = {item['day'].strftime('%d %b'): item['users'] for item in dau_qs}
    
    dau_labels = [(now - timedelta(days=i)).strftime('%d %b') for i in range(29, -1, -1)]
    dau_data = [dau_map.get(label, 0) for label in dau_labels]
    
    daily_active_users = dau_data[-1] if dau_data else 0
    yesterday_dau = dau_data[-2] if len(dau_data) > 1 else 0
    dau_change = round(((daily_active_users - yesterday_dau) / yesterday_dau * 100), 1) if yesterday_dau else 0

    # MAU
    monthly_active_users = base_sessions.filter(start_time__gte=thirty_days_ago).aggregate(users=Count('user', distinct=True))['users'] or 0
    last_month_mau = base_sessions.filter(start_time__gte=sixty_days_ago, start_time__lt=thirty_days_ago).aggregate(users=Count('user', distinct=True))['users'] or 0
    monthly_active_users_change = round(((monthly_active_users - last_month_mau) / last_month_mau * 100), 1) if last_month_mau else 0

    # Session Duration
    avg_session_seconds = base_sessions.filter(start_time__gte=seven_days_ago).aggregate(avg=Avg('duration_seconds'))['avg'] or 0
    avg_session_duration = f"{int(avg_session_seconds // 60)}m {int(avg_session_seconds % 60)}s"

    session_qs = base_sessions.filter(start_time__gte=seven_days_ago).annotate(day=TruncDay('start_time')).values('day').annotate(avg=Avg('duration_seconds')).order_by('day')
    session_map = {item['day'].strftime('%A')[:3]: item['avg'] for item in session_qs}
    
    session_labels = [(now - timedelta(days=i)).strftime('%A')[:3] for i in range(6, -1, -1)]
    session_data = [round(session_map.get(label, 0)/60.0, 1) for label in session_labels]

    # Poster Creation Stats (Last 7 Days)
    poster_created_qs = base_events.filter(timestamp__gte=seven_days_ago, event_type='template_edit').annotate(day=TruncDay('timestamp')).values('day').annotate(c=Count('id')).order_by('day')
    poster_export_qs = base_events.filter(timestamp__gte=seven_days_ago, event_type='poster_export').annotate(day=TruncDay('timestamp')).values('day').annotate(c=Count('id')).order_by('day')
    
    pc_map = {item['day'].strftime('%A')[:3]: item['c'] for item in poster_created_qs}
    pe_map = {item['day'].strftime('%A')[:3]: item['c'] for item in poster_export_qs}
    
    poster_labels = session_labels
    poster_created = [pc_map.get(l, 0) for l in poster_labels]
    poster_exported = [pe_map.get(l, 0) for l in poster_labels]

    # Feature Usage
    feature_labels = ['Templates', 'Text Edit', 'Image Upload', 'Export', 'Sharing']
    f_keys = ['feature_templates', 'feature_text_edit', 'feature_image_upload', 'feature_export', 'feature_sharing']
    
    feature_this_month = [base_events.filter(timestamp__gte=thirty_days_ago, event_type=k).count() for k in f_keys]
    feature_last_month = [base_events.filter(timestamp__lt=thirty_days_ago, timestamp__gte=sixty_days_ago, event_type=k).count() for k in f_keys]
        
    # Conversion Funnel
    funnel_labels = ['Site Visits', 'Sign Ups', 'Viewed Templates', 'Edited Templates', 'Exports']
    f_events = ['site_visit', 'signup', 'template_view', 'template_edit', 'poster_export']
    funnel_data = [base_events.filter(timestamp__gte=thirty_days_ago, event_type=e).count() for e in f_events]
    
    conversion_rate = round((funnel_data[-1] / funnel_data[0] * 100), 1) if funnel_data and funnel_data[0] > 0 else 0
    last_funnel_data = [base_events.filter(timestamp__lt=thirty_days_ago, timestamp__gte=sixty_days_ago, event_type=e).count() for e in f_events]
    last_conversion_rate = round((last_funnel_data[-1] / last_funnel_data[0] * 100), 1) if last_funnel_data and last_funnel_data[0] > 0 else 0
    conversion_rate_change = round(conversion_rate - last_conversion_rate, 1)

    context = {
        'daily_active_users': daily_active_users,
        'daily_active_users_change': dau_change,
        'monthly_active_users': monthly_active_users,
        'monthly_active_users_change': monthly_active_users_change,
        'avg_session_duration': avg_session_duration,
        'avg_session_duration_change': 0, # Could calculate this if needed
        'conversion_rate': conversion_rate,
        'conversion_rate_change': conversion_rate_change,
        
        'chart_dau_labels': json.dumps(dau_labels),
        'chart_dau_data': json.dumps(dau_data),
        
        'chart_poster_labels': json.dumps(poster_labels),
        'chart_poster_created': json.dumps(poster_created),
        'chart_poster_exported': json.dumps(poster_exported),
        
        'chart_session_data': json.dumps(session_data),
        
        'chart_feature_labels': json.dumps(feature_labels),
        'chart_feature_this': json.dumps(feature_this_month),
        'chart_feature_last': json.dumps(feature_last_month),
        
        'chart_funnel_labels': json.dumps(funnel_labels),
        'chart_funnel_data': json.dumps(funnel_data),
    }
    
    return render(request, 'dashboard/pages/analytics.html', context)

@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def subscriptions(request):
    from master.models import SubscriptionPlan
    from django.contrib import messages

    if request.method == 'POST':
        if not request.user.is_superuser:
            return render(request, 'dashboard/pages/403.html', {'error': 'Only Super Administrators can create or modify subscription plans.'}, status=403)
        plan_id = request.POST.get('id')
        name = request.POST.get('name')
        plan_type = request.POST.get('plan_type', 'subscription')
        if plan_type not in {'subscription', 'flex_recharge'}:
            plan_type = 'subscription'
        
        # Read features from text area and convert to a list
        features_text = request.POST.get('features', '')
        features = [f.strip() for f in features_text.split('\n') if f.strip()]
        
        try:
            price = max(float(request.POST.get('price', 0.00) or 0.00), 0.00)
        except ValueError:
            price = 0.00
            
        try:
            raw_duration = int(request.POST.get('duration_days', 0 if plan_type == 'flex_recharge' else 30) or 0)
            duration_days = max(raw_duration, 0 if plan_type == 'flex_recharge' else 1)
        except ValueError:
            duration_days = 0 if plan_type == 'flex_recharge' else 30
            
        try:
            credits = max(int(request.POST.get('credits', 0) or 0), 0)
        except ValueError:
            credits = 0
            
        is_active = request.POST.get('is_active') == 'on'
        
        if plan_id:
            plan = SubscriptionPlan.objects.filter(id=plan_id).first()
            if plan:
                plan.name = name
                plan.plan_type = plan_type
                plan.features = features
                plan.price = price
                plan.duration_days = duration_days
                plan.credits = credits
                plan.is_active = is_active
                plan.save()
                messages.success(request, 'Plan updated successfully!')
        else:
            SubscriptionPlan.objects.create(
                name=name,
                plan_type=plan_type,
                features=features, 
                price=price,
                duration_days=duration_days,
                credits=credits,
                is_active=is_active
            )
            messages.success(request, 'Plan added successfully!')
        return redirect('subscriptions')

    plans = SubscriptionPlan.objects.all()
    
    from users.models import Transaction, Subscription
    from django.db.models import Sum
    from django.utils import timezone
    from datetime import timedelta
    
    total_revenue_dict = Transaction.objects.filter(status='completed').aggregate(total=Sum('amount'))
    total_revenue = total_revenue_dict['total'] or 0
    
    thirty_days_ago = timezone.now() - timedelta(days=30)
    mrr_dict = Transaction.objects.filter(status='completed', created_at__gte=thirty_days_ago).aggregate(total=Sum('amount'))
    mrr = mrr_dict['total'] or 0
    
    active_subscriptions = Subscription.objects.filter(is_active=True, end_date__gt=timezone.now()).count()
    
    transactions_qs = Transaction.objects.select_related('profile__user').order_by('-created_at')
    paginator = Paginator(transactions_qs, 20)
    page_number = request.GET.get('page', 1)
    recent_transactions = paginator.get_page(page_number)
    
    import json
    from dashboard.views import get_monthly_chart_data
    from django.db.models import Count
    
    chart_data = get_monthly_chart_data()
    
    plan_dist = list(Subscription.objects.filter(is_active=True).values('plan_name').annotate(count=Count('id')).order_by('-count'))
    chart_data['plan_labels'] = [item['plan_name'] for item in plan_dist]
    chart_data['plan_counts'] = [item['count'] for item in plan_dist]

    context = {
        'plans': plans,
        'total_revenue': total_revenue,
        'mrr': mrr,
        'active_subscriptions': active_subscriptions,
        'recent_transactions': recent_transactions,
        'page_obj': recent_transactions,
        'chart_data_json': json.dumps(chart_data),
    }
    return render(request, 'dashboard/pages/subscriptions.html', context)

@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def reports(request):
    return render(request, 'dashboard/pages/reports.html')

@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def notifications(request):
    return render(request, 'dashboard/pages/notifications.html')

@role_required([ROLE_SUPERADMIN])
def master_business(request):
    from master.models import BusinessType
    from django.contrib import messages
    if request.method == 'POST':
        item_id = request.POST.get('id')
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        is_active = request.POST.get('is_active') == 'on'
        if item_id:
            item = BusinessType.objects.filter(id=item_id).first()
            if item:
                item.name = name
                item.description = description
                item.is_active = is_active
                item.save()
                messages.success(request, 'Business Type updated!')
        else:
            BusinessType.objects.create(name=name, description=description, is_active=is_active)
            messages.success(request, 'Business Type added!')
        return redirect('masterBusiness')
    items_qs = BusinessType.objects.all().order_by('-created_at')
    paginator = Paginator(items_qs, 20)
    page_number = request.GET.get('page', 1)
    items = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/masterBusiness.html', {'items': items, 'page_obj': items})

@role_required([ROLE_SUPERADMIN])
def master_category(request):
    from master.models import BusinessCategory
    from django.contrib import messages
    if request.method == 'POST':
        item_id = request.POST.get('id')
        name = request.POST.get('name')
        description = request.POST.get('description', '')
        is_active = request.POST.get('is_active') == 'on'
        if item_id:
            item = BusinessCategory.objects.filter(id=item_id).first()
            if item:
                item.name = name
                item.description = description
                item.is_active = is_active
                item.save()
                messages.success(request, 'Business Category updated!')
        else:
            BusinessCategory.objects.create(name=name, description=description, is_active=is_active)
            messages.success(request, 'Business Category added!')
        return redirect('masterCategory')
    items_qs = BusinessCategory.objects.all().order_by('-created_at')
    paginator = Paginator(items_qs, 20)
    page_number = request.GET.get('page', 1)
    items = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/masterCategory.html', {'items': items, 'page_obj': items})

@role_required([ROLE_SUPERADMIN])
def master_city(request):
    from master.models import City
    from django.contrib import messages
    if request.method == 'POST':
        item_id = request.POST.get('id')
        name = request.POST.get('name')
        state = request.POST.get('state', '')
        is_active = request.POST.get('is_active') == 'on'
        if item_id:
            item = City.objects.filter(id=item_id).first()
            if item:
                item.name = name
                item.state = state
                item.is_active = is_active
                item.save()
                messages.success(request, 'City updated!')
        else:
            City.objects.create(name=name, state=state, is_active=is_active)
            messages.success(request, 'City added!')
        return redirect('masterCity')
    items_qs = City.objects.all().order_by('-created_at')
    paginator = Paginator(items_qs, 20)
    page_number = request.GET.get('page', 1)
    items = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/masterCity.html', {'items': items, 'page_obj': items})

@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def master_template_category(request):
    from master.models import TemplateCategory
    from django.contrib import messages
    if request.method == 'POST':
        item_id = request.POST.get('id')
        name = request.POST.get('name')
        parent_category_id = request.POST.get('parent_category', '')
        is_active = request.POST.get('is_active') == 'on'
        image = request.FILES.get('image')
        clear_image = request.POST.get('clear_image') == 'on'
        parent_category = None
        if parent_category_id:
            parent_category = TemplateCategory.objects.filter(id=parent_category_id).first()
        
        if item_id:
            item = TemplateCategory.objects.filter(id=item_id).first()
            if item:
                item.name = name
                item.parent_category = None
                item.is_active = is_active
                if clear_image and not image:
                    item.image.delete(save=False)
                    item.image = None
                if image:
                    if item.image:
                        item.image.delete(save=False)
                    item.image = image
                item.save()
                messages.success(request, 'Template Category updated!')
        else:
            new_item = TemplateCategory(name=name, parent_category=None, is_active=is_active)
            if image:
                new_item.image = image
            new_item.save()
            messages.success(request, 'Template Category added!')
        return redirect('masterTemplateCategory')
    items_qs = TemplateCategory.objects.filter(parent_category__isnull=True).order_by('-created_at')
    paginator = Paginator(items_qs, 20)
    page_number = request.GET.get('page', 1)
    items = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/masterTemplateCategory.html', {'items': items, 'page_obj': items})

@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def master_template_category_detail(request, category_id):
    from master.models import TemplateCategory
    from django.contrib import messages
    from django.shortcuts import get_object_or_404, redirect
    
    category = get_object_or_404(TemplateCategory, id=category_id, parent_category__isnull=True)
    
    if request.method == 'POST':
        item_id = request.POST.get('id')
        name = request.POST.get('name')
        is_active = request.POST.get('is_active') == 'on'
        image = request.FILES.get('image')
        clear_image = request.POST.get('clear_image') == 'on'
        
        if item_id:
            item = TemplateCategory.objects.filter(id=item_id, parent_category=category).first()
            if item:
                item.name = name
                item.is_active = is_active
                if clear_image and not image:
                    item.image.delete(save=False)
                    item.image = None
                if image:
                    if item.image:
                        item.image.delete(save=False)
                    item.image = image
                item.save()
                messages.success(request, 'Template Subcategory updated!')
        else:
            new_item = TemplateCategory(name=name, parent_category=category, is_active=is_active)
            if image:
                new_item.image = image
            new_item.save()
            messages.success(request, 'Template Subcategory added!')
        return redirect('masterTemplateCategoryDetail', category_id=category.id)
        
    subcategories_qs = TemplateCategory.objects.filter(parent_category=category).order_by('-created_at')
    paginator = Paginator(subcategories_qs, 20)
    page_number = request.GET.get('page', 1)
    subcategories = paginator.get_page(page_number)
    
    return render(request, 'dashboard/pages/masterTemplateCategoryDetail.html', {
        'category': category,
        'subcategories': subcategories,
        'page_obj': subcategories
    })

@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def master_template_subcategory(request):
    from master.models import TemplateCategory
    from django.contrib import messages
    if request.method == 'POST':
        item_id = request.POST.get('id')
        name = request.POST.get('name')
        parent_category_id = request.POST.get('parent_category', '')
        is_active = request.POST.get('is_active') == 'on'
        image = request.FILES.get('image')
        clear_image = request.POST.get('clear_image') == 'on'
        
        parent_category = None
        if parent_category_id:
            parent_category = TemplateCategory.objects.filter(id=parent_category_id).first()
        
        if item_id:
            item = TemplateCategory.objects.filter(id=item_id).first()
            if item:
                item.name = name
                item.parent_category = parent_category
                item.is_active = is_active
                if clear_image and not image:
                    item.image.delete(save=False)
                    item.image = None
                if image:
                    if item.image:
                        item.image.delete(save=False)
                    item.image = image
                item.save()
                messages.success(request, 'Template Subcategory updated!')
        else:
            new_item = TemplateCategory(name=name, parent_category=parent_category, is_active=is_active)
            if image:
                new_item.image = image
            new_item.save()
            messages.success(request, 'Template Subcategory added!')
        return redirect('masterTemplateSubcategory')
    
    items_qs = TemplateCategory.objects.filter(parent_category__isnull=False).order_by('-created_at')
    paginator = Paginator(items_qs, 20)
    page_number = request.GET.get('page', 1)
    items = paginator.get_page(page_number)
    parent_categories = TemplateCategory.objects.filter(parent_category__isnull=True).order_by('name')
    return render(request, 'dashboard/pages/masterTemplateSubcategory.html', {
        'items': items,
        'page_obj': items,
        'parent_categories': parent_categories
    })


@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def trending_templates(request):
    from master.models import TrendingTemplate
    from django.contrib import messages
    from django.shortcuts import redirect

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            name = request.POST.get('name')
            image = request.FILES.get('image')
            if name and image:
                TrendingTemplate.objects.create(name=name, image=image)
                messages.success(request, 'Trending Template added successfully!')
            else:
                messages.error(request, 'Name and Image are required.')
        elif action == 'delete':
            item_id = request.POST.get('id')
            if item_id:
                try:
                    item = TrendingTemplate.objects.get(id=item_id)
                    item.delete()
                    messages.success(request, 'Trending Template deleted successfully!')
                except TrendingTemplate.DoesNotExist:
                    messages.error(request, 'Trending Template not found.')
        return redirect('trending_templates')

    templates_qs = TrendingTemplate.objects.all().order_by('-created_at')
    paginator = Paginator(templates_qs, 20)
    page_number = request.GET.get('page', 1)
    templates = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/trending_templates.html', {'templates': templates, 'page_obj': templates})

@role_required([ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER])
def flex_designs(request):
    from master.models import FlexDesign
    from django.contrib import messages
    from django.shortcuts import redirect

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create':
            name = request.POST.get('name')
            image = request.FILES.get('image')
            if name and image:
                FlexDesign.objects.create(name=name, image=image)
                messages.success(request, 'Flex Design added successfully!')
            else:
                messages.error(request, 'Name and Image are required.')
        elif action == 'delete':
            item_id = request.POST.get('id')
            if item_id:
                try:
                    item = FlexDesign.objects.get(id=item_id)
                    item.delete()
                    messages.success(request, 'Flex Design deleted successfully!')
                except FlexDesign.DoesNotExist:
                    messages.error(request, 'Flex Design not found.')
        return redirect('flex_designs')

    designs_qs = FlexDesign.objects.all().order_by('-created_at')
    paginator = Paginator(designs_qs, 20)
    page_number = request.GET.get('page', 1)
    designs = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/flex_designs.html', {'designs': designs, 'page_obj': designs})

@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def feedback_page(request):
    from master.models import Feedback
    from django.contrib import messages
    from django.shortcuts import redirect

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'delete':
            item_id = request.POST.get('id')
            if item_id:
                try:
                    item = Feedback.objects.get(id=item_id)
                    item.delete()
                    messages.success(request, 'Feedback deleted successfully!')
                except Feedback.DoesNotExist:
                    messages.error(request, 'Feedback not found.')
        return redirect('feedback')

    feedbacks_qs = Feedback.objects.select_related('user').all().order_by('-created_at')
    paginator = Paginator(feedbacks_qs, 20)
    page_number = request.GET.get('page', 1)
    feedbacks = paginator.get_page(page_number)
    return render(request, 'dashboard/pages/feedback.html', {'feedbacks': feedbacks, 'page_obj': feedbacks})

@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD, ROLE_CONTENT_MANAGER])
def ai_generated_users(request):
    from users.models import Profile, GeneratedPoster
    from django.db.models import Count
    
    profiles_qs = Profile.objects.annotate(poster_count=Count('generated_posters')).order_by('-created_at')
    
    paginator = Paginator(profiles_qs, 20)
    page_number = request.GET.get('page', 1)
    profiles = paginator.get_page(page_number)
    
    context = {
        'profiles': profiles,
        'page_obj': profiles,
    }
    return render(request, 'dashboard/pages/ai_generated_users.html', context)


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD, ROLE_CONTENT_MANAGER])
def ai_generated_user_posters(request, profile_id):
    from users.models import Profile, GeneratedPoster
    from django.shortcuts import get_object_or_404
    
    profile = get_object_or_404(Profile, id=profile_id)
    posters_qs = profile.generated_posters.all().order_by('-created_at')
    
    paginator = Paginator(posters_qs, 20)
    page_number = request.GET.get('page', 1)
    posters = paginator.get_page(page_number)
    
    context = {
        'profile': profile,
        'posters': posters,
        'page_obj': posters,
    }
    return render(request, 'dashboard/pages/ai_generated_user_posters.html', context)


@role_required([ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD])
def payments_list(request):
    from users.models import Transaction
    from django.core.paginator import Paginator

    payments_qs = Transaction.objects.select_related('profile__user').order_by('-created_at')

    search_query = request.GET.get('search', '').strip()
    tx_type = request.GET.get('type', '').strip()
    tx_status = request.GET.get('status', '').strip()

    if search_query:
        payments_qs = payments_qs.filter(
            Q(profile__user__first_name__icontains=search_query) |
            Q(profile__user__last_name__icontains=search_query) |
            Q(profile__mobile_number__icontains=search_query) |
            Q(plan_name__icontains=search_query) |
            Q(razorpay_order_id__icontains=search_query) |
            Q(razorpay_payment_id__icontains=search_query)
        )
    if tx_type in {'subscription', 'flex_recharge', 'renewal', 'upgrade', 'refund'}:
        payments_qs = payments_qs.filter(transaction_type=tx_type)
    if tx_status in {'completed', 'pending', 'failed', 'refunded'}:
        payments_qs = payments_qs.filter(status=tx_status)

    paginator = Paginator(payments_qs, 20)
    page_number = request.GET.get('page', 1)
    payments = paginator.get_page(page_number)

    context = {
        'payments': payments,
        'page_obj': payments,
        'current_search': search_query,
        'current_type': tx_type,
        'current_status': tx_status,
    }
    return render(request, 'dashboard/pages/payments.html', context)
