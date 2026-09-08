from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, PasswordChangeView
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy

from apps.accounts.authorization import admin_required
from apps.accounts.forms import PoolfolioUserCreationForm, PoolfolioUserUpdateForm
from apps.accounts.middleware import must_change_password
from apps.accounts.models import UserProfile

User = get_user_model()


class PoolfolioLoginView(LoginView):
    template_name = "registration/login.html"

    def get_success_url(self):
        if must_change_password(self.request.user):
            return reverse("accounts:password_change")
        return super().get_success_url()


class RequiredPasswordChangeView(PasswordChangeView):
    template_name = "registration/password_change.html"
    success_url = reverse_lazy("portfolio:dashboard")

    def form_valid(self, form):
        response = super().form_valid(form)
        UserProfile.objects.filter(user=self.request.user).update(must_change_password=False)
        messages.success(self.request, "Your password was changed.")
        return response


@login_required
@admin_required
def user_list(request):
    return render(request, "accounts/user_list.html", {"users": User.objects.order_by("username")})


@login_required
@admin_required
@transaction.atomic
def user_create(request):
    form = PoolfolioUserCreationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Application user created.")
        return redirect("accounts:user_list")
    return render(request, "generic_form.html", {"form": form, "title": "Create user"})


@login_required
@admin_required
@transaction.atomic
def user_update(request, user_id):
    user = get_object_or_404(User, pk=user_id)
    form = PoolfolioUserUpdateForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Application user updated.")
        return redirect("accounts:user_list")
    return render(request, "generic_form.html", {"form": form, "title": f"Edit {user.username}"})
