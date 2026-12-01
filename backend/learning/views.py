from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.response import Response

from accounts.models import User
from accounts.permissions import IsAdmin
from learning.models import Membership, StudentGroup
from learning.serializers import StudentGroupSerializer


class StudentGroupListCreateView(generics.ListCreateAPIView):
    serializer_class = StudentGroupSerializer
    permission_classes = [IsAdmin]
    queryset = StudentGroup.objects.annotate(
        student_count=Count(
            "memberships",
            filter=Q(memberships__user__role=User.Role.STUDENT),
        )
    ).order_by("name")

    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"name": "A group with this name already exists."}
            ) from exc


class StudentGroupDetailView(generics.RetrieveUpdateDestroyAPIView):
    serializer_class = StudentGroupSerializer
    permission_classes = [IsAdmin]
    queryset = StudentGroup.objects.all()

    def perform_update(self, serializer):
        try:
            with transaction.atomic():
                serializer.save()
        except IntegrityError as exc:
            raise serializers.ValidationError(
                {"name": "A group with this name already exists."}
            ) from exc

    def destroy(self, request, *args, **kwargs):
        with transaction.atomic():
            group = get_object_or_404(
                StudentGroup.objects.select_for_update(),
                pk=kwargs["pk"],
            )
            self.check_object_permissions(request, group)
            has_students = Membership.objects.filter(
                group=group,
                user__role=User.Role.STUDENT,
            ).exists()
            if has_students:
                return Response(
                    {
                        "detail": (
                            "Cannot delete this group while students are assigned "
                            "to it. Remove the students first."
                        )
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            group.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
