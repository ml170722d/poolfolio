from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import UserProfile, UserRole


class Command(BaseCommand):
    help = "Create the configured temporary administrator when it does not already exist"

    @transaction.atomic
    def handle(self, *args, **options):
        if not settings.CREATE_DEFAULT_ADMIN:
            self.stdout.write("Default administrator creation is disabled.")
            return

        username = settings.DEFAULT_ADMIN_USERNAME.strip()
        password = settings.DEFAULT_ADMIN_PASSWORD
        if not username or not password:
            raise CommandError(
                "DJANGO_DEFAULT_ADMIN_USERNAME and DJANGO_DEFAULT_ADMIN_PASSWORD are required"
            )

        user_model = get_user_model()
        user, created = user_model.objects.get_or_create(
            username=username,
            defaults={
                "is_active": True,
                "is_staff": True,
                "is_superuser": True,
            },
        )
        if not created:
            if not user.is_superuser:
                raise CommandError(
                    f"User '{username}' already exists but is not a superuser; refusing to alter it"
                )
            UserProfile.objects.get_or_create(
                user=user,
                defaults={"role": UserRole.ADMIN},
            )
            self.stdout.write(f"Default administrator '{username}' already exists; left unchanged.")
            return

        user.set_password(password)
        user.save(update_fields=["password"])
        UserProfile.objects.create(
            user=user,
            role=UserRole.ADMIN,
            must_change_password=True,
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Created temporary administrator '{username}'; password change is required."
            )
        )
