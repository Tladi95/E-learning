from rest_framework.test import APITestCase

from accounts.models import User
from learning.models import Membership, StudentGroup

GROUPS_URL = "/api/learning/groups/"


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
