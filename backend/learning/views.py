from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import User
from accounts.permissions import IsAdmin
from accounts.services import (
    send_or_raise_unavailable,
    send_student_approved_email,
)
from learning.models import Membership, StudentGroup
from learning.serializers import (
    AdminStudentSerializer,
    StudentApprovalSerializer,
    StudentGroupSelectionSerializer,
    StudentGroupSerializer,
)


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


def _admin_students(status_value, *, verified=None):
    students = User.objects.filter(
        role=User.Role.STUDENT,
        status=status_value,
    )
    if verified is True:
        students = students.filter(email_verified_at__isnull=False)
    elif verified is False:
        students = students.filter(email_verified_at__isnull=True)
    return students.prefetch_related("memberships__group").order_by("name", "email")


def _save_memberships(user, group_ids):
    groups_by_id = {
        group.pk: group
        for group in StudentGroup.objects.select_for_update().filter(pk__in=group_ids)
    }
    if len(groups_by_id) != len(group_ids):
        raise serializers.ValidationError(
            {"groups": "One or more selected groups no longer exist."}
        )

    Membership.objects.filter(user=user).delete()
    Membership.objects.bulk_create(
        [
            Membership(user=user, group=groups_by_id[group_id])
            for group_id in group_ids
        ]
    )
    return [groups_by_id[group_id] for group_id in group_ids]


class AdminStudentsView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        return Response(
            {
                "pending_approval": AdminStudentSerializer(
                    _admin_students(User.Status.PENDING_APPROVAL, verified=True),
                    many=True,
                ).data,
                "active": AdminStudentSerializer(
                    _admin_students(User.Status.ACTIVE),
                    many=True,
                ).data,
                "unverified": AdminStudentSerializer(
                    _admin_students(User.Status.UNVERIFIED),
                    many=True,
                ).data,
            }
        )


class PendingStudentCountView(APIView):
    permission_classes = [IsAdmin]

    def get(self, request):
        count = User.objects.filter(
            role=User.Role.STUDENT,
            status=User.Status.PENDING_APPROVAL,
            email_verified_at__isnull=False,
        ).count()
        return Response({"pending_count": count})


class StudentApprovalView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, pk):
        selection = StudentApprovalSerializer(data=request.data)
        selection.is_valid(raise_exception=True)

        with transaction.atomic():
            student = get_object_or_404(
                User.objects.select_for_update(),
                pk=pk,
                role=User.Role.STUDENT,
            )
            if (
                student.status != User.Status.PENDING_APPROVAL
                or student.email_verified_at is None
            ):
                return Response(
                    {"detail": "This student is not awaiting approval."},
                    status=status.HTTP_409_CONFLICT,
                )

            groups = _save_memberships(student, selection.validated_data["groups"])
            student.status = User.Status.ACTIVE
            student.save(update_fields=["status"])

        send_or_raise_unavailable(
            send_student_approved_email,
            student,
            [group.name for group in groups],
        )
        return Response(AdminStudentSerializer(student).data)


class StudentRejectionView(APIView):
    permission_classes = [IsAdmin]

    def post(self, request, pk):
        with transaction.atomic():
            student = get_object_or_404(
                User.objects.select_for_update(),
                pk=pk,
                role=User.Role.STUDENT,
            )
            if (
                student.status != User.Status.PENDING_APPROVAL
                or student.email_verified_at is None
            ):
                return Response(
                    {"detail": "This student is not awaiting approval."},
                    status=status.HTTP_409_CONFLICT,
                )
            Membership.objects.filter(user=student).delete()
            student.status = User.Status.REJECTED
            student.save(update_fields=["status"])
        return Response(AdminStudentSerializer(student).data)


class ActiveStudentGroupsView(APIView):
    permission_classes = [IsAdmin]

    def patch(self, request, pk):
        selection = StudentGroupSelectionSerializer(data=request.data)
        selection.is_valid(raise_exception=True)

        with transaction.atomic():
            student = get_object_or_404(
                User.objects.select_for_update(),
                pk=pk,
                role=User.Role.STUDENT,
                status=User.Status.ACTIVE,
            )
            _save_memberships(student, selection.validated_data["groups"])

        student = User.objects.prefetch_related("memberships__group").get(pk=student.pk)
        return Response(AdminStudentSerializer(student).data)


class ActiveStudentRemovalView(APIView):
    permission_classes = [IsAdmin]

    def delete(self, request, pk):
        with transaction.atomic():
            student = get_object_or_404(
                User.objects.select_for_update(),
                pk=pk,
                role=User.Role.STUDENT,
                status=User.Status.ACTIVE,
            )
            Membership.objects.filter(user=student).delete()
            student.status = User.Status.REJECTED
            student.save(update_fields=["status"])
        return Response(status=status.HTTP_204_NO_CONTENT)
