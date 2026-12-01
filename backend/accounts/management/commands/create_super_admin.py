import environ
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import User


class Command(BaseCommand):
    help = "Create the single verified super admin from environment settings."

    def handle(self, *args, **options):
        if User.objects.filter(role=User.Role.SUPER_ADMIN).exists():
            raise CommandError("A super admin already exists.")

        env = environ.Env()
        try:
            name = env("SUPER_ADMIN_NAME")
            email = env("SUPER_ADMIN_EMAIL")
            password = env("SUPER_ADMIN_PASSWORD")
        except environ.ImproperlyConfigured as exc:
            raise CommandError(
                "Set SUPER_ADMIN_NAME, SUPER_ADMIN_EMAIL, and "
                "SUPER_ADMIN_PASSWORD in the backend .env file."
            ) from exc

        if not all(value.strip() for value in (name, email, password)):
            raise CommandError("Super admin settings must not be blank.")

        try:
            with transaction.atomic():
                user = User(
                    email=email,
                    name=name,
                    role=User.Role.SUPER_ADMIN,
                    status=User.Status.ACTIVE,
                    email_verified_at=timezone.now(),
                )
                user.set_password(password)
                user.save()
        except IntegrityError as exc:
            raise CommandError(
                "A super admin already exists or the email is already in use."
            ) from exc

        self.stdout.write(self.style.SUCCESS(f"Created super admin {email}."))
