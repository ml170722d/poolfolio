from django.shortcuts import redirect
from django.urls import reverse

from apps.accounts.models import UserProfile


def must_change_password(user) -> bool:
    if not user.is_authenticated:
        return False
    try:
        return user.userprofile.must_change_password
    except UserProfile.DoesNotExist:
        return False


class RequirePasswordChangeMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if must_change_password(request.user):
            allowed_paths = {
                reverse("accounts:password_change"),
                reverse("logout"),
            }
            if request.path_info not in allowed_paths:
                return redirect("accounts:password_change")
        return self.get_response(request)
