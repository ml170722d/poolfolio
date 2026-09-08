# Create your tests here.
from io import StringIO

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import UserProfile, UserRole

User = get_user_model()

DEFAULT_ADMIN_SETTINGS = {
	"CREATE_DEFAULT_ADMIN": True,
	"DEFAULT_ADMIN_USERNAME": "admin",
	"DEFAULT_ADMIN_PASSWORD": "admin",
}


@pytest.mark.django_db
@override_settings(**DEFAULT_ADMIN_SETTINGS)
def test_default_admin_is_created_once_and_never_reset():
	output = StringIO()
	call_command("ensure_default_admin", stdout=output)

	user = User.objects.get(username="admin")
	profile = UserProfile.objects.get(user=user)
	assert user.check_password("admin")
	assert user.is_active
	assert user.is_staff
	assert user.is_superuser
	assert profile.role == UserRole.ADMIN
	assert profile.must_change_password

	user.set_password("Already-Changed-Password-2026!")
	user.save(update_fields=["password"])
	profile.must_change_password = False
	profile.save(update_fields=["must_change_password"])

	call_command("ensure_default_admin", stdout=output)
	user.refresh_from_db()
	profile.refresh_from_db()
	assert user.check_password("Already-Changed-Password-2026!")
	assert not user.check_password("admin")
	assert not profile.must_change_password
	assert "left unchanged" in output.getvalue()


@pytest.mark.django_db
@override_settings(**DEFAULT_ADMIN_SETTINGS)
def test_temporary_admin_must_change_password_before_using_application(client):
	call_command("ensure_default_admin", stdout=StringIO())

	response = client.post(
		reverse("login"),
		{"username": "admin", "password": "admin"},
	)
	assert response.status_code == 302
	assert response.url == reverse("accounts:password_change")

	response = client.get(reverse("portfolio:dashboard"))
	assert response.status_code == 302
	assert response.url == reverse("accounts:password_change")

	response = client.get(reverse("accounts:password_change"))
	assert response.status_code == 200
	assert b"temporary password" in response.content

	new_password = "Family-Portfolio-Admin-2026!"
	response = client.post(
		reverse("accounts:password_change"),
		{
			"old_password": "admin",
			"new_password1": new_password,
			"new_password2": new_password,
		},
	)
	assert response.status_code == 302
	assert response.url == reverse("portfolio:dashboard")

	user = User.objects.get(username="admin")
	assert user.check_password(new_password)
	assert not user.userprofile.must_change_password
	assert client.get(reverse("portfolio:dashboard")).status_code == 200


@pytest.mark.django_db
@override_settings(CREATE_DEFAULT_ADMIN=False)
def test_default_admin_creation_can_be_disabled():
	call_command("ensure_default_admin", stdout=StringIO())
	assert not User.objects.filter(username="admin").exists()
