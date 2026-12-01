import os
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import TestCase

from accounts.models import User


class SuperAdminTests(TestCase):
    def create_super_admin(self, email):
        user = User(
            email=email,
            name="Test Super Admin",
            role=User.Role.SUPER_ADMIN,
        )
        user.set_password("test-password")
        user.save()
        return user

    def test_database_allows_only_one_super_admin(self):
        self.create_super_admin("first@example.com")

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                self.create_super_admin("second@example.com")

    def test_user_manager_cannot_create_super_admin(self):
        with self.assertRaisesMessage(
            ValueError,
            "Create the super admin with the management command.",
        ):
            User.objects.create_user(
                email="owner@example.com",
                name="Site Owner",
                role=User.Role.SUPER_ADMIN,
            )

    def test_command_creates_verified_active_super_admin_once(self):
        settings = {
            "SUPER_ADMIN_NAME": "Site Owner",
            "SUPER_ADMIN_EMAIL": "owner@example.com",
            "SUPER_ADMIN_PASSWORD": "secure-test-password",
        }
        with patch.dict(os.environ, settings):
            call_command("create_super_admin")

            user = User.objects.get(email=settings["SUPER_ADMIN_EMAIL"])
            self.assertEqual(user.role, User.Role.SUPER_ADMIN)
            self.assertEqual(user.status, User.Status.ACTIVE)
            self.assertIsNotNone(user.email_verified_at)
            self.assertTrue(user.check_password(settings["SUPER_ADMIN_PASSWORD"]))

            with self.assertRaises(CommandError):
                call_command("create_super_admin")
