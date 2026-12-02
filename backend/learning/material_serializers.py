import re

from rest_framework import serializers

from learning.constants import MAX_FILE_SIZE_BYTES
from learning.models import Material, MaterialFile, StudentGroup

FILE_TYPE_BY_EXTENSION = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".webm": "video/webm",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".txt": "text/plain",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".zip": "application/zip",
}

GENERIC_FILE_TYPES = {"", "application/octet-stream"}
ZIP_FILE_TYPES = {"application/zip", "application/x-zip-compressed"}


def normalize_file_details(file_name, file_type, size_bytes):
    normalized_name = file_name.strip().replace("\\", "/").rsplit("/", 1)[-1]
    if (
        not normalized_name
        or len(normalized_name) > 255
        or any(ord(character) < 32 for character in normalized_name)
    ):
        raise serializers.ValidationError(
            {"file_name": "Enter a valid file name under 256 characters."}
        )

    extension = "." + normalized_name.rsplit(".", 1)[-1].lower()
    expected_type = FILE_TYPE_BY_EXTENSION.get(extension)
    if expected_type is None:
        raise serializers.ValidationError(
            {"file_name": "This file type is not supported."}
        )
    if size_bytes > MAX_FILE_SIZE_BYTES:
        raise serializers.ValidationError(
            {"size_bytes": "Files must be 50 MB or smaller."}
        )
    if size_bytes < 1:
        raise serializers.ValidationError({"size_bytes": "The file cannot be empty."})

    supplied_type = file_type.strip().lower().split(";", 1)[0].strip()
    accepted_types = {expected_type, *GENERIC_FILE_TYPES}
    if extension == ".zip":
        accepted_types.update(ZIP_FILE_TYPES)
    if supplied_type not in accepted_types:
        raise serializers.ValidationError(
            {"file_type": "The file type does not match its file extension."}
        )
    return normalized_name, expected_type


class MaterialGroupIdsField(serializers.ListField):
    child = serializers.IntegerField(min_value=1)

    def __init__(self, **kwargs):
        super().__init__(allow_empty=True, **kwargs)

    def to_internal_value(self, data):
        group_ids = super().to_internal_value(data)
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


class MaterialFileSerializer(serializers.ModelSerializer):
    class Meta:
        model = MaterialFile
        fields = ["id", "file_name", "file_type", "size_bytes"]
        read_only_fields = fields


class AdminMaterialSerializer(serializers.ModelSerializer):
    files = MaterialFileSerializer(many=True, read_only=True)
    groups = serializers.SerializerMethodField()

    class Meta:
        model = Material
        fields = [
            "id",
            "title",
            "description",
            "kind",
            "created_at",
            "files",
            "groups",
        ]
        read_only_fields = fields

    def get_groups(self, instance):
        return [
            {"id": relation.group_id, "name": relation.group.name}
            for relation in instance.material_groups.all()
        ]


class StudentMaterialSerializer(serializers.ModelSerializer):
    files = MaterialFileSerializer(many=True, read_only=True)
    groups = serializers.SerializerMethodField()

    class Meta:
        model = Material
        fields = [
            "id",
            "title",
            "description",
            "kind",
            "created_at",
            "files",
            "groups",
        ]
        read_only_fields = fields

    def get_groups(self, instance):
        return [
            {"id": relation.group_id, "name": relation.group.name}
            for relation in instance.student_visible_material_groups
        ]


class MaterialUploadSigningSerializer(serializers.Serializer):
    file_name = serializers.CharField(max_length=1024)
    file_type = serializers.CharField(max_length=255, allow_blank=True, required=False)
    size_bytes = serializers.IntegerField(
        min_value=1,
        max_value=MAX_FILE_SIZE_BYTES,
    )

    def validate(self, attrs):
        file_name, file_type = normalize_file_details(
            attrs["file_name"],
            attrs.get("file_type", ""),
            attrs["size_bytes"],
        )
        attrs["file_name"] = file_name
        attrs["file_type"] = file_type
        return attrs


class MaterialFileInputSerializer(serializers.Serializer):
    file_key = serializers.CharField(max_length=1024)
    file_name = serializers.CharField(max_length=255)
    file_type = serializers.CharField(max_length=255)
    size_bytes = serializers.IntegerField(min_value=1, max_value=MAX_FILE_SIZE_BYTES)

    def validate(self, attrs):
        file_name, file_type = normalize_file_details(
            attrs["file_name"],
            attrs["file_type"],
            attrs["size_bytes"],
        )
        user = self.context["request"].user
        key_parts = attrs["file_key"].split("/")
        if (
            len(key_parts) != 4
            or key_parts[0] != "materials"
            or key_parts[1] != str(user.pk)
            or not re.fullmatch(r"[a-f0-9]{32}", key_parts[2])
            or key_parts[3] != file_name
        ):
            raise serializers.ValidationError(
                {"file_key": "This upload does not belong to your account."}
            )
        attrs["file_name"] = file_name
        attrs["file_type"] = file_type
        return attrs


class MaterialCreateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255)
    description = serializers.CharField(required=False, allow_blank=True, default="")
    kind = serializers.ChoiceField(choices=Material.Kind.choices)
    groups = MaterialGroupIdsField()
    files = MaterialFileInputSerializer(many=True, allow_empty=False)

    def validate_files(self, files):
        keys = [uploaded_file["file_key"] for uploaded_file in files]
        if len(set(keys)) != len(keys):
            raise serializers.ValidationError("Each uploaded file must be unique.")
        return files


class MaterialUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=255, required=False)
    description = serializers.CharField(required=False, allow_blank=True)
    groups = MaterialGroupIdsField(required=False)
