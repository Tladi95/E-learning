from django.conf import settings
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.permissions import IsActiveStudent
from learning.material_serializers import StudentMaterialSerializer
from learning.material_storage import (
    StorageNotConfigured,
    StorageOperationError,
    create_download_url,
)
from learning.models import Material, MaterialFile, MaterialGroup, StudentGroup


class StudentFileStorageUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "File storage is unavailable or not configured."
    default_code = "file_storage_unavailable"


def _handle_storage_error(error):
    if isinstance(error, StorageNotConfigured):
        raise StudentFileStorageUnavailable(str(error)) from error
    raise StudentFileStorageUnavailable() from error


def _student_materials(user):
    visible_groups = (
        MaterialGroup.objects.filter(group__memberships__user=user)
        .select_related("group")
        .order_by("group__name")
    )
    return (
        Material.objects.filter(material_groups__group__memberships__user=user)
        .prefetch_related(
            "files",
            Prefetch(
                "material_groups",
                queryset=visible_groups,
                to_attr="student_visible_material_groups",
            ),
        )
        .distinct()
        .order_by("-created_at", "-pk")
    )


class StudentGroupListView(APIView):
    permission_classes = [IsActiveStudent]

    def get(self, request):
        groups = (
            StudentGroup.objects.filter(memberships__user=request.user)
            .order_by("name")
            .distinct()
            .values("id", "name")
        )
        return Response(list(groups))


class StudentMaterialListView(APIView):
    permission_classes = [IsActiveStudent]

    def get(self, request):
        materials = _student_materials(request.user)
        group_id = request.query_params.get("group")
        if group_id is not None:
            try:
                group_id = int(group_id)
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError(
                    {"group": "Select one of your groups."}
                ) from exc
            group = get_object_or_404(
                StudentGroup.objects.filter(memberships__user=request.user),
                pk=group_id,
            )
            materials = materials.filter(material_groups__group=group)
        return Response(StudentMaterialSerializer(materials, many=True).data)


class StudentMaterialDetailView(APIView):
    permission_classes = [IsActiveStudent]

    def get(self, request, pk):
        material = get_object_or_404(_student_materials(request.user), pk=pk)
        return Response(StudentMaterialSerializer(material).data)


class StudentMaterialFileUrlView(APIView):
    permission_classes = [IsActiveStudent]

    def get(self, request, pk, file_pk, disposition):
        material = get_object_or_404(_student_materials(request.user), pk=pk)
        uploaded_file = get_object_or_404(
            MaterialFile.objects.filter(material=material),
            pk=file_pk,
        )
        if disposition == "inline" and not (
            uploaded_file.file_type.startswith("video/")
            or uploaded_file.file_type == "application/pdf"
            or uploaded_file.file_type.startswith("image/")
        ):
            raise serializers.ValidationError(
                {"detail": "Preview is not available for this file type."}
            )

        try:
            url = create_download_url(
                uploaded_file.file_key,
                uploaded_file.file_type,
                uploaded_file.file_name,
                disposition,
            )
        except (StorageNotConfigured, StorageOperationError) as exc:
            _handle_storage_error(exc)
        return Response(
            {
                "url": url,
                "expires_in": settings.AWS_S3_DOWNLOAD_URL_TTL,
            }
        )
