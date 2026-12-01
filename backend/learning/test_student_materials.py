from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.test import override_settings
from rest_framework.test import APITestCase

from accounts.models import User
from learning.material_storage import create_download_url
from learning.models import (
    Material,
    MaterialFile,
    MaterialGroup,
    Membership,
    StudentGroup,
)

STUDENT_GROUPS_URL = "/api/learning/student/groups/"
STUDENT_MATERIALS_URL = "/api/learning/student/materials/"


class StudentMaterialAccessApiTests(APITestCase):
    def create_user(self, email, role, status):
        return User.objects.create_user(
            email=email,
            name=email.split("@")[0],
            password="a-strong-password",
            role=role,
            status=status,
        )

    def setUp(self):
        self.student = self.create_user(
            "student@example.com",
            User.Role.STUDENT,
            User.Status.ACTIVE,
        )
        self.other_student = self.create_user(
            "other-student@example.com",
            User.Role.STUDENT,
            User.Status.ACTIVE,
        )
        self.unassigned_student = self.create_user(
            "unassigned@example.com",
            User.Role.STUDENT,
            User.Status.ACTIVE,
        )
        self.admin = self.create_user(
            "admin@example.com",
            User.Role.ADMIN,
            User.Status.ACTIVE,
        )
        self.group = StudentGroup.objects.create(name="Year 1")
        self.second_group = StudentGroup.objects.create(name="Year 2")
        self.other_group = StudentGroup.objects.create(name="Year 3")
        Membership.objects.create(user=self.student, group=self.group)
        Membership.objects.create(user=self.student, group=self.second_group)
        Membership.objects.create(user=self.other_student, group=self.other_group)
        self.material = self.create_material(
            "Shared lesson",
            [self.group, self.second_group, self.other_group],
        )
        self.file = MaterialFile.objects.create(
            material=self.material,
            file_key="materials/1/0123456789abcdef0123456789abcdef/lesson.pdf",
            file_name="lesson.pdf",
            file_type="application/pdf",
            size_bytes=1234,
        )

    def create_material(self, title, groups):
        material = Material.objects.create(
            title=title,
            description="Lesson details",
            kind=Material.Kind.DOCUMENT,
            created_by=self.admin,
        )
        MaterialGroup.objects.bulk_create(
            [MaterialGroup(material=material, group=group) for group in groups]
        )
        return material

    def test_student_sees_only_their_groups_and_material_groups_without_duplicates(self):
        other_material = self.create_material("Private lesson", [self.other_group])
        self.client.force_login(self.student)

        groups = self.client.get(STUDENT_GROUPS_URL)
        materials = self.client.get(STUDENT_MATERIALS_URL)
        filtered = self.client.get(f"{STUDENT_MATERIALS_URL}?group={self.group.pk}")
        denied_group_filter = self.client.get(
            f"{STUDENT_MATERIALS_URL}?group={self.other_group.pk}"
        )

        self.assertEqual(groups.status_code, 200)
        self.assertEqual(
            groups.data,
            [
                {"id": self.group.pk, "name": self.group.name},
                {"id": self.second_group.pk, "name": self.second_group.name},
            ],
        )
        self.assertEqual(materials.status_code, 200)
        self.assertEqual(
            [item["id"] for item in materials.data],
            [self.material.pk],
        )
        self.assertEqual(
            materials.data[0]["groups"],
            [
                {"id": self.group.pk, "name": self.group.name},
                {"id": self.second_group.pk, "name": self.second_group.name},
            ],
        )
        self.assertEqual([item["id"] for item in filtered.data], [self.material.pk])
        self.assertEqual(denied_group_filter.status_code, 404)
        self.assertNotIn(other_material.pk, [item["id"] for item in materials.data])

    def test_non_member_cannot_read_material_details_or_request_file_urls(self):
        self.client.force_login(self.unassigned_student)
        with patch("learning.student_material_views.create_download_url") as sign_url:
            detail = self.client.get(f"{STUDENT_MATERIALS_URL}{self.material.pk}/")
            preview = self.client.get(
                f"{STUDENT_MATERIALS_URL}{self.material.pk}/files/{self.file.pk}/preview/"
            )
            download = self.client.get(
                f"{STUDENT_MATERIALS_URL}{self.material.pk}/files/{self.file.pk}/download/"
            )

        self.assertEqual(
            [detail.status_code, preview.status_code, download.status_code],
            [404, 404, 404],
        )
        sign_url.assert_not_called()

    def test_removing_group_membership_immediately_removes_material_and_file_access(self):
        private_material = self.create_material("Year 1 only", [self.group])
        private_file = MaterialFile.objects.create(
            material=private_material,
            file_key="materials/1/2123456789abcdef0123456789abcdef/private.pdf",
            file_name="private.pdf",
            file_type="application/pdf",
            size_bytes=1234,
        )
        self.client.force_login(self.student)
        initial_ids = {
            row["id"] for row in self.client.get(STUDENT_MATERIALS_URL).data
        }
        self.assertEqual(initial_ids, {self.material.pk, private_material.pk})

        Membership.objects.filter(user=self.student, group=self.group).delete()

        self.assertEqual(
            self.client.get(STUDENT_GROUPS_URL).data,
            [{"id": self.second_group.pk, "name": self.second_group.name}],
        )
        self.assertEqual(
            [row["id"] for row in self.client.get(STUDENT_MATERIALS_URL).data],
            [self.material.pk],
        )
        self.assertEqual(
            self.client.get(
                f"{STUDENT_MATERIALS_URL}{private_material.pk}/"
            ).status_code,
            404,
        )
        with patch("learning.student_material_views.create_download_url") as sign_url:
            download = self.client.get(
                f"{STUDENT_MATERIALS_URL}{private_material.pk}/files/{private_file.pk}/download/"
            )
        self.assertEqual(download.status_code, 404)
        sign_url.assert_not_called()

    @patch(
        "learning.student_material_views.create_download_url",
        return_value="https://storage.example/file",
    )
    def test_member_can_request_preview_and_attachment_download_urls(self, sign_url):
        self.client.force_login(self.student)
        preview = self.client.get(
            f"{STUDENT_MATERIALS_URL}{self.material.pk}/files/{self.file.pk}/preview/"
        )
        download = self.client.get(
            f"{STUDENT_MATERIALS_URL}{self.material.pk}/files/{self.file.pk}/download/"
        )

        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.data["url"], "https://storage.example/file")
        self.assertEqual(preview.data["expires_in"], 600)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(
            [call.args[3] for call in sign_url.call_args_list],
            ["inline", "attachment"],
        )
        self.assertTrue(
            all(call.args[:3] == (
                self.file.file_key,
                self.file.file_type,
                self.file.file_name,
            ) for call in sign_url.call_args_list)
        )

    def test_non_previewable_file_is_still_available_as_download(self):
        document = MaterialFile.objects.create(
            material=self.material,
            file_key="materials/1/1123456789abcdef0123456789abcdef/lesson.doc",
            file_name="lesson.doc",
            file_type="application/msword",
            size_bytes=1234,
        )
        self.client.force_login(self.student)
        with patch(
            "learning.student_material_views.create_download_url",
            return_value="https://storage.example/file",
        ) as sign_url:
            preview = self.client.get(
                f"{STUDENT_MATERIALS_URL}{self.material.pk}/files/{document.pk}/preview/"
            )
            download = self.client.get(
                f"{STUDENT_MATERIALS_URL}{self.material.pk}/files/{document.pk}/download/"
            )

        self.assertEqual(preview.status_code, 400)
        self.assertEqual(download.status_code, 200)
        self.assertEqual(sign_url.call_count, 1)
        self.assertEqual(sign_url.call_args.args[3], "attachment")

    def test_file_from_different_material_cannot_be_accessed_through_material_id(self):
        other_material = self.create_material("Another lesson", [self.group])
        self.client.force_login(self.student)
        with patch("learning.student_material_views.create_download_url") as sign_url:
            response = self.client.get(
                f"{STUDENT_MATERIALS_URL}{other_material.pk}/files/{self.file.pk}/download/"
            )

        self.assertEqual(response.status_code, 404)
        sign_url.assert_not_called()

    def test_admin_and_inactive_students_cannot_use_student_material_api(self):
        inactive_student = self.create_user(
            "pending@example.com",
            User.Role.STUDENT,
            User.Status.PENDING_APPROVAL,
        )
        for user in (self.admin, inactive_student):
            self.client.force_login(user)
            self.assertEqual(self.client.get(STUDENT_GROUPS_URL).status_code, 403)
            self.assertEqual(self.client.get(STUDENT_MATERIALS_URL).status_code, 403)


class StudentDownloadUrlSigningTests(APITestCase):
    @override_settings(
        AWS_STORAGE_BUCKET_NAME="learning-tests",
        AWS_ACCESS_KEY_ID="test-access-key",
        AWS_SECRET_ACCESS_KEY="test-secret-key",
        AWS_S3_REGION_NAME="auto",
        AWS_S3_ENDPOINT_URL="https://objects.example.test",
        AWS_S3_ADDRESSING_STYLE="path",
        AWS_S3_DOWNLOAD_URL_TTL=300,
    )
    def test_presigned_download_url_has_expiring_inline_or_attachment_response_headers(self):
        download_url = create_download_url(
            "materials/1/0123456789abcdef0123456789abcdef/lesson notes.pdf",
            "application/pdf",
            "lesson notes.pdf",
            "attachment",
        )
        preview_url = create_download_url(
            "materials/1/0123456789abcdef0123456789abcdef/lesson notes.pdf",
            "application/pdf",
            "lesson notes.pdf",
            "inline",
        )

        self.assertIn("objects.example.test/learning-tests/", download_url)
        download_disposition = parse_qs(urlsplit(download_url).query)[
            "response-content-disposition"
        ][0]
        preview_disposition = parse_qs(urlsplit(preview_url).query)[
            "response-content-disposition"
        ][0]
        self.assertEqual(
            download_disposition,
            "attachment; filename*=UTF-8''lesson%20notes.pdf",
        )
        self.assertTrue(preview_disposition.startswith("inline;"))
