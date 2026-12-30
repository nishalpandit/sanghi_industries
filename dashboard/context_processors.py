from .permissions import (
    get_user_role,
    ROLE_SUPERADMIN,
    ROLE_SUPPORT_LEAD,
    ROLE_CONTENT_MANAGER,
)


def admin_role_context(request):
    """
    Context processor adding current admin role flags to template contexts.
    Safely checks request.user.
    """
    user = getattr(request, 'user', None)
    if not user or not user.is_authenticated:
        return {
            'admin_role': None,
            'is_superadmin': False,
            'is_support_lead': False,
            'is_content_manager': False,
            'can_manage_users': False,
            'can_adjust_credits': False,
            'can_manage_plans': False,
            'can_manage_content': False,
            'can_delete_users': False,
        }

    role = get_user_role(user)
    return {
        'admin_role': role,
        'is_superadmin': role == ROLE_SUPERADMIN,
        'is_support_lead': role == ROLE_SUPPORT_LEAD,
        'is_content_manager': role == ROLE_CONTENT_MANAGER,
        'can_manage_users': role in [ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD],
        'can_adjust_credits': role in [ROLE_SUPERADMIN, ROLE_SUPPORT_LEAD],
        'can_manage_plans': role == ROLE_SUPERADMIN,
        'can_manage_content': role in [ROLE_SUPERADMIN, ROLE_CONTENT_MANAGER],
        'can_delete_users': role == ROLE_SUPERADMIN,
    }
