from django.core import mail
from django.test import override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from accounts.models import User
from learning.models import Membership, StudentGroup

GROUPS_URL = "/api/learning/groups/"
STUDENTS_URL = "/api/learning/students/"
PENDING_COUNT_URL = f"{STUDENTS_URL}pending-count/"


class StudentGroupApiTests(APITestCase):
    def create_user(self, email, role, status):
        return User.objects.create_user(
            email=email,
            name=email.split("@")[0],
            password="a-strong-password",
            role=role,
            status=status,
        )

    def setUp(self):
        self.admin = self.create_user(
            "admin@example.com",
            User.Role.ADMIN,
            User.Status.ACTIVE,
        )
        self.student = self.create_user(
            "student@example.com",
            User.Role.STUDENT,
            User.Status.ACTIVE,
        )
        self.group = StudentGroup.objects.create(name="Year 1")

    def create_pending_student(self, email="pending@example.com", *, verified=True):
        student = self.create_user(
            email,
            User.Role.STUDENT,
            User.Status.PENDING_APPROVAL,
        )
        if verified:
            student.email_verified_at = timezone.now()
            student.save(update_fields=["email_verified_at"])
        return student

    def test_admin_can_create_rename_and_delete_empty_group(self):
        self.client.force_login(self.admin)

        created = self.client.post(
            GROUPS_URL,
            {"name": "Science"},
            format="json",
        )
        group_id = created.data["id"]
        renamed = self.client.patch(
            f"{GROUPS_URL}{group_id}/",
            {"name": "Natural Science"},
            format="json",
        )
        deleted = self.client.delete(f"{GROUPS_URL}{group_id}/")

        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["student_count"], 0)
        self.assertEqual(renamed.status_code, 200)
        self.assertEqual(renamed.data["name"], "Natural Science")
        self.assertEqual(deleted.status_code, 204)
        self.assertFalse(StudentGroup.objects.filter(pk=group_id).exists())

    def test_list_returns_student_count_for_each_group(self):
        Membership.objects.create(user=self.student, group=self.group)
        self.create_user(
            "second-student@example.com",
            User.Role.STUDENT,
            User.Status.PENDING_APPROVAL,
        )
        self.client.force_login(self.admin)

        response = self.client.get(GROUPS_URL)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data[0]["name"], "Year 1")
        self.assertEqual(response.data[0]["student_count"], 1)

    def test_cannot_delete_group_with_students(self):
        Membership.objects.create(user=self.student, group=self.group)
        self.client.force_login(self.admin)

        response = self.client.delete(f"{GROUPS_URL}{self.group.pk}/")

        self.assertEqual(response.status_code, 409)
        self.assertIn("students are assigned", response.data["detail"])
        self.assertTrue(StudentGroup.objects.filter(pk=self.group.pk).exists())

    def test_student_cannot_use_any_group_endpoint(self):
        self.client.force_login(self.student)
        endpoints = [
            self.client.get(GROUPS_URL),
            self.client.post(GROUPS_URL, {"name": "Private"}, format="json"),
            self.client.get(f"{GROUPS_URL}{self.group.pk}/"),
            self.client.patch(
                f"{GROUPS_URL}{self.group.pk}/",
                {"name": "Renamed"},
                format="json",
            ),
            self.client.delete(f"{GROUPS_URL}{self.group.pk}/"),
        ]

        self.assertEqual([response.status_code for response in endpoints], [403] * 5)
        self.assertFalse(StudentGroup.objects.filter(name="Private").exists())

    def test_admin_lists_only_verified_pending_students_and_shows_other_statuses(self):
        pending = self.create_pending_student()
        unverified_pending = self.create_pending_student(
            "pending-unverified@example.com",
            verified=False,
        )
        unverified = self.create_user(
            "unverified@example.com",
            User.Role.STUDENT,
            User.Status.UNVERIFIED,
        )
        self.client.force_login(self.admin)

        response = self.client.get(STUDENTS_URL)
        pending_count = self.client.get(PENDING_COUNT_URL)

        self.assertEqual(response.status_code, 200)
        pending_ids = [student["id"] for student in response.data["pending_approval"]]
        active_ids = [student["id"] for student in response.data["active"]]
        unverified_ids = [student["id"] for student in response.data["unverified"]]
        self.assertEqual(pending_ids, [pending.pk])
        self.assertNotIn(unverified_pending.pk, pending_ids)
        self.assertEqual(active_ids, [self.student.pk])
        self.assertEqual(unverified_ids, [unverified.pk])
        self.assertEqual(pending_count.data, {"pending_count": 1})

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_admin_approves_student_with_groups_and_sends_approval_email(self):
        pending = self.create_pending_student()
        self.client.force_login(self.admin)

        response = self.client.post(
            f"{STUDENTS_URL}{pending.pk}/approve/",
            {"groups": [self.group.pk]},
            format="json",
        )

        pending.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(pending.status, User.Status.ACTIVE)
        self.assertTrue(
            Membership.objects.filter(user=pending, group=self.group).exists()
        )
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [pending.email])
        self.assertIn(
            "Your account is approved. You were added to: Year 1. "
            "Log in to see your materials.",
            mail.outbox[0].body,
        )

    def test_approval_requires_at_least_one_existing_group(self):
        pending = self.create_pending_student()
        self.client.force_login(self.admin)

        no_groups = self.client.post(
            f"{STUDENTS_URL}{pending.pk}/approve/",
            {"groups": []},
            format="json",
        )
        missing_group = self.client.post(
            f"{STUDENTS_URL}{pending.pk}/approve/",
            {"groups": [9999]},
            format="json",
        )

        pending.refresh_from_db()
        self.assertEqual(no_groups.status_code, 400)
        self.assertEqual(missing_group.status_code, 400)
        self.assertEqual(pending.status, User.Status.PENDING_APPROVAL)
        self.assertFalse(Membership.objects.filter(user=pending).exists())

    def test_admin_can_reject_pending_student(self):
        pending = self.create_pending_student()
        self.client.force_login(self.admin)

        response = self.client.post(f"{STUDENTS_URL}{pending.pk}/reject/")

        pending.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(pending.status, User.Status.REJECTED)

    def test_admin_can_update_active_groups_and_remove_student(self):
        self.client.force_login(self.admin)
        second_group = StudentGroup.objects.create(name="Year 2")

        updated = self.client.patch(
            f"{STUDENTS_URL}{self.student.pk}/groups/",
            {"groups": [self.group.pk, second_group.pk]},
            format="json",
        )
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(
            {group["id"] for group in updated.data["groups"]},
            {self.group.pk, second_group.pk},
        )

        cleared = self.client.patch(
            f"{STUDENTS_URL}{self.student.pk}/groups/",
            {"groups": []},
            format="json",
        )
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.data["groups"], [])
        self.assertFalse(Membership.objects.filter(user=self.student).exists())

        removed = self.client.delete(f"{STUDENTS_URL}{self.student.pk}/")

        self.student.refresh_from_db()
        self.assertEqual(removed.status_code, 204)
        self.assertEqual(self.student.status, User.Status.REJECTED)
        self.assertFalse(Membership.objects.filter(user=self.student).exists())

    def test_student_cannot_access_student_management_endpoints(self):
        pending = self.create_pending_student()
        self.client.force_login(self.student)
        endpoints = [
            self.client.get(STUDENTS_URL),
            self.client.get(PENDING_COUNT_URL),
            self.client.post(
                f"{STUDENTS_URL}{pending.pk}/approve/",
                {"groups": [self.group.pk]},
                format="json",
            ),
            self.client.post(f"{STUDENTS_URL}{pending.pk}/reject/"),
            self.client.patch(
                f"{STUDENTS_URL}{self.student.pk}/groups/",
                {"groups": []},
                format="json",
            ),
            self.client.delete(f"{STUDENTS_URL}{self.student.pk}/"),
        ]

        self.assertEqual([response.status_code for response in endpoints], [403] * 6)
