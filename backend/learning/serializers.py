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
