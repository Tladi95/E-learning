from rest_framework import serializers

from accounts.models import User
from learning.models import Membership, StudentGroup


class StudentGroupSerializer(serializers.ModelSerializer):
    student_count = serializers.SerializerMethodField()

    class Meta:
        model = StudentGroup
        fields = ["id", "name", "created_at", "student_count"]
        read_only_fields = ["id", "created_at", "student_count"]

    def get_student_count(self, instance):
        annotated_count = getattr(instance, "student_count", None)
        if annotated_count is not None:
            return annotated_count
        return Membership.objects.filter(
            group=instance,
            user__role=User.Role.STUDENT,
        ).count()


class AdminStudentSerializer(serializers.ModelSerializer):
    groups = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = ["id", "name", "email", "email_verified_at", "groups"]

    def get_groups(self, instance):
        return [
            {"id": membership.group_id, "name": membership.group.name}
            for membership in instance.memberships.all()
        ]


class StudentGroupSelectionSerializer(serializers.Serializer):
    groups = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=True,
    )

    def validate_groups(self, group_ids):
        if len(set(group_ids)) != len(group_ids):
            raise serializers.ValidationError("Each group may only be selected once.")
        existing_ids = set(
            StudentGroup.objects.filter(pk__in=group_ids).values_list("pk", flat=True)
        )
        if existing_ids != set(group_ids):
            raise serializers.ValidationError(
                "One or more selected groups do not exist."
            )
        return group_ids


class StudentApprovalSerializer(StudentGroupSelectionSerializer):
    groups = serializers.ListField(
        child=serializers.IntegerField(min_value=1),
        allow_empty=False,
    )
