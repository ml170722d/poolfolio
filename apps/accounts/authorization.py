from functools import wraps

from django.core.exceptions import PermissionDenied

from apps.accounts.models import UserProfile, UserRole


def role_for(user) -> str:
    if user.is_superuser:
        return UserRole.ADMIN
    try:
        return user.userprofile.role
    except (AttributeError, UserProfile.DoesNotExist):
        return UserRole.READ_ONLY


def admin_required(view):
    @wraps(view)
    def wrapped(request, *args, **kwargs):
        if role_for(request.user) != UserRole.ADMIN:
            raise PermissionDenied("Administrator access is required")
        return view(request, *args, **kwargs)

    return wrapped


def can_manage_financial_data(user) -> bool:
    return role_for(user) == UserRole.ADMIN
