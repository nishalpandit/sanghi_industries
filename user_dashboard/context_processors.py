from master.models import SubscriptionPlan


def subscription_plans_processor(request):
    try:
        plans = SubscriptionPlan.objects.filter(is_active=True).order_by('price')
    except Exception:
        plans = []

    sidebar_avatar_url = ''
    sidebar_initial = 'G'
    subscription_status = 'Free Plan'
    subscription_status_color = '#94a3b8'

    user = getattr(request, 'user', None)
    if user and user.is_authenticated:
        display_name = (user.first_name or user.get_full_name() or user.username or 'U').strip()
        sidebar_initial = display_name[0].upper() if display_name else 'U'

        try:
            profile = getattr(user, 'profile', None)
            if profile:
                if profile.profile_picture:
                    try:
                        sidebar_avatar_url = profile.profile_picture.url
                    except Exception:
                        sidebar_avatar_url = ''

                sub = getattr(profile, 'subscription', None)
                if sub:
                    sub.expire_if_needed()
                    plan_name = sub.plan_name or 'Free'
                    if plan_name.lower() == 'free':
                        subscription_status = 'Free Plan'
                        subscription_status_color = '#94a3b8'
                    elif sub.is_expired:
                        subscription_status = f'{plan_name} · Expired'
                        subscription_status_color = '#f87171'
                    elif not sub.is_active:
                        subscription_status = f'{plan_name} · Inactive'
                        subscription_status_color = '#f87171'
                    else:
                        subscription_status = f'{plan_name} · Active'
                        subscription_status_color = '#10b981'
        except Exception:
            pass

    return {
        'global_subscription_plans': plans,
        'sidebar_avatar_url': sidebar_avatar_url,
        'sidebar_initial': sidebar_initial,
        'subscription_status': subscription_status,
        'subscription_status_color': subscription_status_color,
    }
