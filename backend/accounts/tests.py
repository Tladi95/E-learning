import hashlib
import os
import re
from datetime import timedelta
from unittest.mock import patch

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import IntegrityError, transaction
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase, APIRequestFactory
from django.test import TestCase

from accounts.models import User
from accounts.permissions import IsActiveStudent, IsAdmin, IsSuperAdmin
from accounts.services import issue_email_token
from learning.models import EmailToken

AUTH_URL = "/api/auth/"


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


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AuthApiTests(APITestCase):
    def setUp(self):
        cache.clear()

    def create_user(
        self,
        email="student@example.com",
        role=User.Role.STUDENT,
        status_value=User.Status.ACTIVE,
        password="a-strong-password",
    ):
        return User.objects.create_user(
            email=email,
            name="Test User",
            password=password,
            role=role,
            status=status_value,
        )

    def signup(self, email="new-student@example.com"):
        response = self.client.post(
            f"{AUTH_URL}signup/",
            {
                "name": "New Student",
                "email": email,
                "password": "a-strong-password",
            },
            format="json",
        )
        return response

    def verification_token_from_email(self):
        return re.search(
            r"[?&]token=([A-Za-z0-9_-]+)",
            mail.outbox[0].body,
        ).group(1)

    def test_signup_creates_only_unverified_student_and_hashes_email_token(self):
        response = self.signup()

        self.assertEqual(response.status_code, 201)
        user = User.objects.get(email="new-student@example.com")
        self.assertEqual(user.role, User.Role.STUDENT)
        self.assertEqual(user.status, User.Status.UNVERIFIED)
        self.assertEqual(user.memberships.count(), 0)
        self.assertTrue(user.password.startswith("argon2$"))

        raw_token = self.verification_token_from_email()
        stored_token = EmailToken.objects.get(user=user)
        self.assertNotEqual(stored_token.token_hash, raw_token)
        self.assertEqual(
            stored_token.token_hash,
            hashlib.sha256(raw_token.encode()).hexdigest(),
        )
        self.assertLessEqual(
            stored_token.expires_at - timezone.now(),
            timedelta(hours=24),
        )

    def test_signup_ignores_public_role_and_always_creates_student(self):
        response = self.client.post(
            f"{AUTH_URL}signup/",
            {
                "name": "New Student",
                "email": "new-student@example.com",
                "password": "a-strong-password",
                "role": User.Role.ADMIN,
            },
            format="json",
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(
            User.objects.get(email="new-student@example.com").role,
            User.Role.STUDENT,
        )

    def test_signup_returns_password_validation_errors(self):
        response = self.client.post(
            f"{AUTH_URL}signup/",
            {
                "name": "New Student",
                "email": "new-student@example.com",
                "password": "password",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("password", response.data)

    def test_wrong_role_and_wrong_password_use_same_error(self):
        self.create_user(email="admin@example.com", role=User.Role.ADMIN)
        wrong_tab = self.client.post(
            f"{AUTH_URL}login/",
            {
                "email": "admin@example.com",
                "password": "a-strong-password",
                "account_type": "STUDENT",
            },
            format="json",
        )
        wrong_password = self.client.post(
            f"{AUTH_URL}login/",
            {
                "email": "admin@example.com",
                "password": "wrong-password",
                "account_type": "ADMIN",
            },
            format="json",
        )

        self.assertEqual(wrong_tab.status_code, 401)
        self.assertEqual(wrong_tab.data, wrong_password.data)
        self.assertEqual(wrong_tab.data["detail"], "Invalid email or password")

    def test_unverified_student_is_blocked_with_resend_message(self):
        self.create_user(
            status_value=User.Status.UNVERIFIED,
        )
        response = self.client.post(
            f"{AUTH_URL}login/",
            {
                "email": "student@example.com",
                "password": "a-strong-password",
                "account_type": "STUDENT",
            },
            format="json",
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.data["code"], "email_not_verified")
        self.assertFalse("_auth_user_id" in self.client.session)

    def test_student_verification_is_single_use_and_notifies_admins(self):
        self.create_user(
            email="admin@example.com",
            role=User.Role.ADMIN,
            status_value=User.Status.ACTIVE,
        )
        self.signup()
        raw_token = self.verification_token_from_email()

        response = self.client.post(
            f"{AUTH_URL}verify-email/",
            {"token": raw_token},
            format="json",
        )
        second_response = self.client.post(
            f"{AUTH_URL}verify-email/",
            {"token": raw_token},
            format="json",
        )
        student = User.objects.get(email="new-student@example.com")

        self.assertEqual(response.status_code, 200)
        self.assertIn("waiting for admin approval", response.data["detail"])
        self.assertEqual(student.status, User.Status.PENDING_APPROVAL)
        self.assertIsNotNone(student.email_verified_at)
        self.assertEqual(second_response.status_code, 400)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(mail.outbox[1].bcc, ["admin@example.com"])

    def test_expired_verification_token_is_rejected(self):
        self.signup()
        raw_token = self.verification_token_from_email()
        EmailToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))

        response = self.client.post(
            f"{AUTH_URL}verify-email/",
            {"token": raw_token},
            format="json",
        )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            User.objects.get(email="new-student@example.com").status,
            User.Status.UNVERIFIED,
        )

    def test_session_login_and_me_endpoint(self):
        self.create_user()
        response = self.client.post(
            f"{AUTH_URL}login/",
            {
                "email": "student@example.com",
                "password": "a-strong-password",
                "account_type": "STUDENT",
            },
            format="json",
        )
        current_user = self.client.get(f"{AUTH_URL}me/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["user"]["status"], User.Status.ACTIVE)
        self.assertEqual(current_user.data["user"]["email"], "student@example.com")
        self.assertTrue(response.cookies["sessionid"]["httponly"])

    def test_admin_invite_sets_password_and_activates_account(self):
        admin = self.create_user(
            email="invited-admin@example.com",
            role=User.Role.ADMIN,
            status_value=User.Status.INVITED,
        )
        raw_token = issue_email_token(admin, EmailToken.Type.ADMIN_INVITE)

        response = self.client.post(
            f"{AUTH_URL}accept-invite/",
            {"token": raw_token, "password": "another-strong-password"},
            format="json",
        )

        admin.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(admin.status, User.Status.ACTIVE)
        self.assertIsNotNone(admin.email_verified_at)
        self.assertTrue(admin.check_password("another-strong-password"))

    def test_password_reset_changes_password_and_consumes_token(self):
        student = self.create_user()
        raw_token = issue_email_token(student, EmailToken.Type.RESET_PASSWORD)
        data = {"token": raw_token, "password": "new-strong-password"}

        response = self.client.post(
            f"{AUTH_URL}password-reset/confirm/",
            data,
            format="json",
        )
        repeated = self.client.post(
            f"{AUTH_URL}password-reset/confirm/",
            data,
            format="json",
        )
        student.refresh_from_db()

        self.assertEqual(response.status_code, 200)
        self.assertTrue(student.check_password("new-strong-password"))
        self.assertEqual(repeated.status_code, 400)

    def test_password_reset_request_is_generic_and_emails_existing_account(self):
        self.create_user(email="reset-me@example.com")

        known = self.client.post(
            f"{AUTH_URL}password-reset/",
            {"email": "reset-me@example.com"},
            format="json",
        )
        unknown = self.client.post(
            f"{AUTH_URL}password-reset/",
            {"email": "not-found@example.com"},
            format="json",
        )

        self.assertEqual(known.status_code, 200)
        self.assertEqual(known.data, unknown.data)
        self.assertEqual(len(mail.outbox), 1)
        token = EmailToken.objects.get(
            type=EmailToken.Type.RESET_PASSWORD,
        )
        self.assertNotIn(
            re.search(r"[?&]token=([A-Za-z0-9_-]+)", mail.outbox[0].body).group(1),
            token.token_hash,
        )

    def test_resend_verification_is_limited(self):
        self.signup()
        responses = [
            self.client.post(
                f"{AUTH_URL}resend-verification/",
                {"email": "new-student@example.com"},
                format="json",
            )
            for _ in range(4)
        ]

        self.assertEqual([response.status_code for response in responses], [200, 200, 200, 429])


class PermissionTests(TestCase):
    def setUp(self):
        self.factory = APIRequestFactory()

    def test_role_permissions_match_active_account_states(self):
        super_admin = User(
            email="owner@example.com",
            name="Owner",
            role=User.Role.SUPER_ADMIN,
            status=User.Status.ACTIVE,
        )
        admin = User(
            email="admin@example.com",
            name="Admin",
            role=User.Role.ADMIN,
            status=User.Status.ACTIVE,
        )
        pending_student = User(
            email="pending@example.com",
            name="Pending",
            role=User.Role.STUDENT,
            status=User.Status.PENDING_APPROVAL,
        )
        active_student = User(
            email="student@example.com",
            name="Student",
            role=User.Role.STUDENT,
            status=User.Status.ACTIVE,
        )
        request = self.factory.get("/")

        request.user = super_admin
        self.assertTrue(IsSuperAdmin().has_permission(request, None))
        self.assertTrue(IsAdmin().has_permission(request, None))
        request.user = admin
        self.assertFalse(IsSuperAdmin().has_permission(request, None))
        self.assertTrue(IsAdmin().has_permission(request, None))
        request.user = pending_student
        self.assertFalse(IsActiveStudent().has_permission(request, None))
        request.user = active_student
        self.assertTrue(IsActiveStudent().has_permission(request, None))


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class RoleEndpointTests(APITestCase):
    def create_user(
        self,
        role,
        status_value=User.Status.ACTIVE,
        email=None,
    ):
        return User.objects.create_user(
            email=email or f"{role.lower()}-{status_value.lower()}@example.com",
            name=role.title(),
            password="a-strong-password",
            role=role,
            status=status_value,
        )

    def test_role_endpoints_enforce_server_side_permissions(self):
        admin = self.create_user(User.Role.ADMIN)
        student = self.create_user(User.Role.STUDENT)
        pending_student = self.create_user(
            User.Role.STUDENT,
            User.Status.PENDING_APPROVAL,
        )
        super_admin = User(
            email="super-admin@example.com",
            name="Super Admin",
            role=User.Role.SUPER_ADMIN,
            status=User.Status.ACTIVE,
        )
        super_admin.set_password("a-strong-password")
        super_admin.save()

        self.client.force_login(admin)
        self.assertEqual(self.client.get(f"{AUTH_URL}admin/").status_code, 200)
        self.assertEqual(self.client.get(f"{AUTH_URL}super-admin/").status_code, 403)

        self.client.force_login(super_admin)
        self.assertEqual(self.client.get(f"{AUTH_URL}super-admin/").status_code, 200)

        self.client.force_login(student)
        self.assertEqual(self.client.get(f"{AUTH_URL}student/").status_code, 200)
        self.assertEqual(self.client.get(f"{AUTH_URL}admin/").status_code, 403)

        self.client.force_login(pending_student)
        self.assertEqual(self.client.get(f"{AUTH_URL}student/").status_code, 403)


class CsrfProtectionTests(TestCase):
    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_anonymous_signup_requires_csrf_token(self):
        cache.clear()
        client = APIClient(enforce_csrf_checks=True)
        response = client.post(
            f"{AUTH_URL}signup/",
            {
                "name": "New Student",
                "email": "new-student@example.com",
                "password": "a-strong-password",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 403)

        csrf_response = client.get(f"{AUTH_URL}csrf/")
        allowed = client.post(
            f"{AUTH_URL}signup/",
            {
                "name": "New Student",
                "email": "new-student@example.com",
                "password": "a-strong-password",
            },
            format="json",
            HTTP_X_CSRFTOKEN=csrf_response.data["csrfToken"],
        )

        self.assertEqual(allowed.status_code, 201)
