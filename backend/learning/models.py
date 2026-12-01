from django.conf import settings
from django.db import models


class StudentGroup(models.Model):
    name = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class Membership(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="memberships",
    )
    group = models.ForeignKey(
        StudentGroup,
        on_delete=models.CASCADE,
        related_name="memberships",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "group"],
                name="learning_unique_membership",
            )
        ]


class Material(models.Model):
    class Kind(models.TextChoices):
        VIDEO = "VIDEO", "Video"
        DOCUMENT = "DOCUMENT", "Document"
        ASSIGNMENT = "ASSIGNMENT", "Assignment"
        OTHER = "OTHER", "Other"

    title = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="materials",
    )

    def __str__(self):
        return self.title


class MaterialFile(models.Model):
    material = models.ForeignKey(
        Material,
        on_delete=models.CASCADE,
        related_name="files",
    )
    file_key = models.CharField(max_length=1024, unique=True)
    file_name = models.CharField(max_length=255)
    file_type = models.CharField(max_length=255)
    size_bytes = models.PositiveBigIntegerField()


class MaterialGroup(models.Model):
    material = models.ForeignKey(
        Material,
        on_delete=models.CASCADE,
        related_name="material_groups",
    )
    group = models.ForeignKey(
        StudentGroup,
        on_delete=models.CASCADE,
        related_name="material_groups",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["material", "group"],
                name="learning_unique_material_group",
            )
        ]


class EmailToken(models.Model):
    class Type(models.TextChoices):
        VERIFY_EMAIL = "VERIFY_EMAIL", "Verify email"
        RESET_PASSWORD = "RESET_PASSWORD", "Reset password"
        ADMIN_INVITE = "ADMIN_INVITE", "Admin invite"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="email_tokens",
    )
    token_hash = models.CharField(max_length=128)
    type = models.CharField(max_length=20, choices=Type.choices)
    expires_at = models.DateTimeField()
    used_at = models.DateTimeField(null=True, blank=True)


class AuditLog(models.Model):
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )
    action = models.CharField(max_length=100)
    target_id = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
