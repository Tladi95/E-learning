import hashlib
import json
import os
import re
from datetime import timedelta
from unittest.mock import patch

from django.conf import settings
from django.core import mail
from django.core.exceptions import ImproperlyConfigured
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.contrib.sessions.models import Session
from django.db import IntegrityError, transaction
from django.test import SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase, APIRequestFactory
from django.test import TestCase

from accounts.email_backends import EmailJSBackend
from accounts.models import PendingSuperAdminChange, User
from accounts.permissions import IsActiveStudent, IsAdmin, IsSuperAdmin
from accounts.services import issue_email_token
from learning.models import AuditLog, EmailToken

AUTH_URL = "/api/auth/"
SUPER_ADMIN_ADMINS_URL = f"{AUTH_URL}super-admin/admins/"


@override_settings(
    EMAILJS_SERVICE_ID="service_test",
    EMAILJS_TEMPLATE_ID="template_test",
    EMAILJS_PUBLIC_KEY="public_test",
    EMAILJS_PRIVATE_KEY="private_test",
)
class EmailJSBackendTests(SimpleTestCase):
    @patch("accounts.email_backends.urlopen")
    def test_sends_template_data_to_emailjs(self, mock_urlopen):
        mock_response = mock_urlopen.return_value.__enter__.return_value
        mock_response.status = 200
        message = mail.EmailMessage(
            "Verify account",
            "Please verify your email.",
            to=["student@example.com"],
            bcc=["admin@example.com"],
        )

        sent = EmailJSBackend().send_messages([message])

        self.assertEqual(sent, 1)
        request = mock_urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["service_id"], "service_test")
        self.assertEqual(payload["template_id"], "template_test")
        self.assertEqual(payload["user_id"], "public_test")
        self.assertEqual(payload["accessToken"], "private_test")
        self.assertEqual(
            payload["template_params"],
            {
                "to_email": "student@example.com",
                "cc_email": "",
                "bcc_email": "admin@example.com",
                "subject": "Verify account",
                "message_body": "Please verify your email.",
            },
        )

    @patch("accounts.email_backends.urlopen")
    def test_raises_delivery_error_for_http_failure(self, mock_urlopen):
        from urllib.error import HTTPError

        mock_urlopen.side_effect = HTTPError(
            "https://api.emailjs.com/api/v1.0/email/send",
            429,
            "Rate limit",
            {},
            None,
        )
        message = mail.EmailMessage(
            "Verify account",
            "Please verify your email.",
            to=["student@example.com"],
        )

        with self.assertRaisesRegex(OSError, "HTTP status 429"):
            EmailJSBackend().send_messages([message])

    @override_settings(EMAILJS_PRIVATE_KEY="")
    def test_requires_private_key(self):
        with self.assertRaises(ImproperlyConfigured):
            EmailJSBackend()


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


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SuperAdminManagementTests(APITestCase):
    def setUp(self):
        self.super_admin = User(
            email="owner@example.com",
            name="Site Owner",
            role=User.Role.SUPER_ADMIN,
            status=User.Status.ACTIVE,
            email_verified_at=timezone.now(),
        )
        self.super_admin.set_password("current-super-admin-password")
        self.super_admin.save()
        self.client.force_login(self.super_admin)

    def create_admin(self, email, status_value=User.Status.ACTIVE):
        return User.objects.create_user(
            email=email,
            name="Managed Admin",
            password="current-admin-password",
            role=User.Role.ADMIN,
            status=status_value,
        )

    @staticmethod
    def token_from_email(message):
        return re.search(r"[?&]token=([A-Za-z0-9_-]+)", message.body).group(1)

    def test_super_admin_invites_admin_with_48_hour_token_and_audit(self):
        response = self.client.post(
            SUPER_ADMIN_ADMINS_URL,
            {"name": "New Admin", "email": "new-admin@example.com"},
            format="json",
        )

        invited = User.objects.get(email="new-admin@example.com")
        token = EmailToken.objects.get(
            user=invited,
            type=EmailToken.Type.ADMIN_INVITE,
        )
        remaining = token.expires_at - timezone.now()
        raw_token = self.token_from_email(mail.outbox[0])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(invited.role, User.Role.ADMIN)
        self.assertEqual(invited.status, User.Status.INVITED)
        self.assertEqual(invited.invited_by, self.super_admin)
        self.assertLessEqual(remaining, timedelta(hours=48))
        self.assertGreater(remaining, timedelta(hours=47))
        self.assertNotEqual(token.token_hash, raw_token)
        self.assertIn("/accept-invite?token=", mail.outbox[0].body)
        self.assertTrue(
            AuditLog.objects.filter(
                actor=self.super_admin,
                action="ADMIN_INVITED",
                target_id=str(invited.pk),
            ).exists()
        )

    def test_resend_invalidates_old_invite_token_and_audits_both_sends(self):
        created = self.client.post(
            SUPER_ADMIN_ADMINS_URL,
            {"name": "New Admin", "email": "new-admin@example.com"},
            format="json",
        )
        invited_id = created.data["id"]
        first_token = self.token_from_email(mail.outbox[0])

        resent = self.client.post(f"{SUPER_ADMIN_ADMINS_URL}{invited_id}/resend/")
        second_token = self.token_from_email(mail.outbox[1])
        first_acceptance = self.client.post(
            f"{AUTH_URL}accept-invite/",
            {"token": first_token, "password": "another-strong-password"},
            format="json",
        )
        second_acceptance = self.client.post(
            f"{AUTH_URL}accept-invite/",
            {"token": second_token, "password": "another-strong-password"},
            format="json",
        )
        repeated_acceptance = self.client.post(
            f"{AUTH_URL}accept-invite/",
            {"token": second_token, "password": "another-strong-password"},
            format="json",
        )

        self.assertEqual(resent.status_code, 200)
        self.assertNotEqual(first_token, second_token)
        self.assertEqual(first_acceptance.status_code, 400)
        self.assertEqual(second_acceptance.status_code, 200)
        self.assertEqual(repeated_acceptance.status_code, 400)
        self.assertEqual(
            set(
                AuditLog.objects.filter(target_id=str(invited_id)).values_list(
                    "action",
                    flat=True,
                )
            ),
            {"ADMIN_INVITED", "ADMIN_INVITE_RESENT"},
        )

    def test_admin_list_contains_only_invited_and_active_admins(self):
        active = self.create_admin("active-admin@example.com")
        invited = self.create_admin(
            "invited-admin@example.com",
            User.Status.INVITED,
        )
        self.create_admin("revoked-admin@example.com", User.Status.REJECTED)

        response = self.client.get(SUPER_ADMIN_ADMINS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            {admin["id"] for admin in response.data},
            {active.pk, invited.pk},
        )
        invited_row = next(row for row in response.data if row["id"] == invited.pk)
        self.assertIsNone(invited_row["last_login"])

    def test_revoke_marks_admin_rejected_ends_sessions_and_audits(self):
        admin = self.create_admin("active-admin@example.com")
        admin_client = APIClient()
        admin_client.force_login(admin)
        self.assertEqual(admin_client.get(f"{AUTH_URL}admin/").status_code, 200)

        self_revoke = self.client.delete(
            f"{SUPER_ADMIN_ADMINS_URL}{self.super_admin.pk}/"
        )
        response = self.client.delete(f"{SUPER_ADMIN_ADMINS_URL}{admin.pk}/")
        admin.refresh_from_db()

        self.assertEqual(self_revoke.status_code, 404)
        self.assertEqual(self.super_admin.role, User.Role.SUPER_ADMIN)
        self.assertEqual(response.status_code, 204)
        self.assertEqual(admin.status, User.Status.REJECTED)
        self.assertEqual(admin_client.get(f"{AUTH_URL}admin/").status_code, 403)
        login_attempt = self.client.post(
            f"{AUTH_URL}login/",
            {
                "email": admin.email,
                "password": "current-admin-password",
                "account_type": "ADMIN",
            },
            format="json",
        )
        self.assertEqual(login_attempt.status_code, 401)
        self.assertFalse(
            any(
                session.get_decoded().get("_auth_user_id") == str(admin.pk)
                for session in Session.objects.filter(
                    expire_date__gt=timezone.now()
                )
            )
        )
        self.assertTrue(
            AuditLog.objects.filter(
                actor=self.super_admin,
                action="ADMIN_REVOKED",
                target_id=str(admin.pk),
            ).exists()
        )

    def test_regular_admin_cannot_manage_admins_or_super_admin_settings(self):
        admin = self.create_admin("regular-admin@example.com")
        self.client.force_login(admin)

        listed = self.client.get(SUPER_ADMIN_ADMINS_URL)
        invited = self.client.post(
            SUPER_ADMIN_ADMINS_URL,
            {"name": "Blocked", "email": "blocked@example.com"},
            format="json",
        )
        revoked = self.client.delete(f"{SUPER_ADMIN_ADMINS_URL}{admin.pk}/")
        changed = self.client.post(
            f"{AUTH_URL}super-admin/account/change-request/",
            {
                "current_password": "current-admin-password",
                "new_email": "owner-new@example.com",
            },
            format="json",
        )

        self.assertEqual(
            [
                listed.status_code,
                invited.status_code,
                revoked.status_code,
                changed.status_code,
            ],
            [403, 403, 403, 403],
        )
        self.assertFalse(User.objects.filter(email="blocked@example.com").exists())

    def test_super_admin_email_change_requires_password_and_email_confirmation(self):
        request_url = f"{AUTH_URL}super-admin/account/change-request/"
        wrong_password = self.client.post(
            request_url,
            {
                "current_password": "wrong-password",
                "new_email": "new-owner@example.com",
            },
            format="json",
        )
        requested = self.client.post(
            request_url,
            {
                "current_password": "current-super-admin-password",
                "new_email": "new-owner@example.com",
            },
            format="json",
        )

        self.assertEqual(wrong_password.status_code, 400)
        self.assertEqual(requested.status_code, 200)
        self.assertEqual(mail.outbox[0].to, ["new-owner@example.com"])
        self.super_admin.refresh_from_db()
        self.assertEqual(self.super_admin.email, "owner@example.com")
        pending_change = PendingSuperAdminChange.objects.get(user=self.super_admin)
        token = self.token_from_email(mail.outbox[0])
        confirmed = self.client.post(
            f"{AUTH_URL}super-admin/account/change-confirm/",
            {"token": token},
            format="json",
        )
        repeated = self.client.post(
            f"{AUTH_URL}super-admin/account/change-confirm/",
            {"token": token},
            format="json",
        )
        self.super_admin.refresh_from_db()
        pending_change.refresh_from_db()

        self.assertEqual(confirmed.status_code, 200)
        self.assertEqual(repeated.status_code, 400)
        self.assertEqual(self.super_admin.email, "new-owner@example.com")
        self.assertIsNotNone(self.super_admin.email_verified_at)
        self.assertIsNotNone(pending_change.used_at)

    def test_super_admin_password_change_stores_hash_and_ends_other_sessions(self):
        other_client = APIClient()
        other_client.force_login(self.super_admin)
        requested = self.client.post(
            f"{AUTH_URL}super-admin/account/change-request/",
            {
                "current_password": "current-super-admin-password",
                "new_password": "another-strong-password",
            },
            format="json",
        )
        pending_change = PendingSuperAdminChange.objects.get(user=self.super_admin)
        token = self.token_from_email(mail.outbox[0])
        self.assertEqual(requested.status_code, 200)
        self.assertEqual(mail.outbox[0].to, ["owner@example.com"])
        self.assertTrue(pending_change.new_password_hash.startswith("argon2$"))
        self.assertTrue(
            self.super_admin.check_password("current-super-admin-password")
        )

        confirmed = self.client.post(
            f"{AUTH_URL}super-admin/account/change-confirm/",
            {"token": token},
            format="json",
        )
        self.super_admin.refresh_from_db()

        self.assertEqual(confirmed.status_code, 200)
        self.assertTrue(confirmed.data["password_changed"])
        self.assertTrue(self.super_admin.check_password("another-strong-password"))
        self.assertEqual(
            self.client.get(f"{AUTH_URL}me/").data["user"]["email"],
            "owner@example.com",
        )
        self.assertEqual(
            other_client.get(f"{AUTH_URL}super-admin/").status_code,
            403,
        )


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
    def test_auth_cookies_allow_cross_origin_production_requests(self):
        expected_samesite = "Lax" if settings.DEBUG else "None"
        csrf_response = self.client.get(f"{AUTH_URL}csrf/")
        csrf_cookie = csrf_response.cookies["csrftoken"]

        self.assertEqual(settings.SESSION_COOKIE_SAMESITE, expected_samesite)
        self.assertEqual(settings.CSRF_COOKIE_SAMESITE, expected_samesite)
        self.assertEqual(csrf_cookie["samesite"], expected_samesite)
        self.assertEqual(bool(csrf_cookie["secure"]), not settings.DEBUG)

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
