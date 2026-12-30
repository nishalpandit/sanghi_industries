from functools import wraps
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.shortcuts import render, redirect
from django.http import JsonResponse, HttpResponseForbidden
from django.core.exceptions import PermissionDenied


ROLE_SUPERADMIN = 'superadmin'
ROLE_SUPPORT_LEAD = 'support_lead'
ROLE_CONTENT_MANAGER = 'content_manager'

ROLE_GROUPS = {
    ROLE_SUPERADMIN: 'Super Administrator',
    ROLE_SUPPORT_LEAD: 'Operations / Support Lead',
    ROLE_CONTENT_MANAGER: 'Content Manager',
}


def get_user_role(user):
    """
    Returns the highest admin role slug for the given user.
    """
    if not user or not user.is_authenticated:
        return None
    if user.is_superuser:
        return ROLE_SUPERADMIN

    group_names = set(user.groups.values_list('name', flat=True))
    if ROLE_GROUPS[ROLE_SUPERADMIN] in group_names:
        return ROLE_SUPERADMIN
    if ROLE_GROUPS[ROLE_SUPPORT_LEAD] in group_names:
        return ROLE_SUPPORT_LEAD
    if ROLE_GROUPS[ROLE_CONTENT_MANAGER] in group_names:
        return ROLE_CONTENT_MANAGER
    if user.is_staff:
        # Fallback for generic staff members
        return ROLE_SUPPORT_LEAD
    return None


def user_has_any_role(user, allowed_roles):
    """
    Check if the user has any of the specified roles.
    Superuser always passes.
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    user_role = get_user_role(user)
    return user_role in allowed_roles


def role_required(allowed_roles):
    """
    Decorator for views that checks whether a user has a specific role.
    Usage:
        @role_required(['superadmin', 'support_lead'])
        def my_view(request): ...
    """
    if isinstance(allowed_roles, str):
        allowed_roles = [allowed_roles]

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect('login')

            if user_has_any_role(request.user, allowed_roles):
                return view_func(request, *args, **kwargs)

            # Access denied
            is_ajax = (
                request.headers.get('x-requested-with') == 'XMLHttpRequest'
                or 'application/json' in request.headers.get('accept', '')
                or request.content_type == 'application/json'
                or request.GET.get('format') == 'json'
            )
            if is_ajax:
                return JsonResponse({
                    'success': False,
                    'error': 'Forbidden',
                    'message': 'You do not have the required role to perform this action.',
                    'required_roles': allowed_roles,
                }, status=403)

            return render(request, 'dashboard/pages/403.html', status=403)

        return _wrapped_view
    return decorator


class AdminRoleRequiredMixin:
    """
    CBV mixin that checks if the current user has any of the allowed roles.
    """
    allowed_roles = [ROLE_SUPERADMIN]

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('login')
        if not user_has_any_role(request.user, self.allowed_roles):
            if request.headers.get('x-requested-with') == 'XMLHttpRequest':
                return JsonResponse({
                    'success': False,
                    'error': 'Forbidden',
                    'message': 'You do not have permission for this resource.'
                }, status=403)
            return render(request, 'dashboard/pages/403.html', status=403)
        return super().dispatch(request, *args, **kwargs)


def setup_admin_roles():
    """
    Creates the 3 primary admin groups and assigns default permissions.
    Safe to execute multiple times (idempotent).
    """
    groups = {}
    for role_slug, group_name in ROLE_GROUPS.items():
        group, _ = Group.objects.get_or_create(name=group_name)
        groups[role_slug] = group

    # Setup permissions for Operations / Support Lead
    from users.models import Profile, Subscription, BrandKit
    from master.models import Feedback, Template
    support_group = groups[ROLE_SUPPORT_LEAD]
    support_cts = [
        ContentType.objects.get_for_model(Profile),
        ContentType.objects.get_for_model(Subscription),
        ContentType.objects.get_for_model(BrandKit),
        ContentType.objects.get_for_model(Feedback),
        ContentType.objects.get_for_model(Template),
    ]
    support_perms = Permission.objects.filter(content_type__in=support_cts)
    support_group.permissions.set(support_perms)

    # Setup permissions for Content Manager
    from master.models import TemplateCategory, Template, TrendingTemplate, FlexDesign
    content_group = groups[ROLE_CONTENT_MANAGER]
    content_cts = [
        ContentType.objects.get_for_model(TemplateCategory),
        ContentType.objects.get_for_model(Template),
        ContentType.objects.get_for_model(TrendingTemplate),
        ContentType.objects.get_for_model(FlexDesign),
    ]
    content_perms = Permission.objects.filter(content_type__in=content_cts)
    content_group.permissions.set(content_perms)

    return groups

