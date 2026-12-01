from urllib.parse import quote

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from storages.backends.s3 import S3Storage


class StorageNotConfigured(Exception):
    pass


class StorageOperationError(Exception):
    pass


class UploadedObjectNotFound(Exception):
    pass


def _storage():
    if not settings.AWS_STORAGE_BUCKET_NAME:
        raise StorageNotConfigured(
            "Set AWS_STORAGE_BUCKET_NAME and configure S3-compatible credentials."
        )
    if bool(settings.AWS_ACCESS_KEY_ID) != bool(settings.AWS_SECRET_ACCESS_KEY):
        raise StorageNotConfigured(
            "Set both AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY."
        )
    return S3Storage()


def create_upload_url(file_key, file_type):
    storage = _storage()
    try:
        return storage.connection.meta.client.generate_presigned_post(
            Bucket=storage.bucket_name,
            Key=file_key,
            Fields={"Content-Type": file_type},
            Conditions=[
                {"Content-Type": file_type},
                ["content-length-range", 1, 2 * 1024 * 1024 * 1024],
            ],
            ExpiresIn=settings.AWS_S3_UPLOAD_URL_TTL,
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError("Could not create an upload URL.") from exc


def get_uploaded_object(file_key):
    storage = _storage()
    try:
        response = storage.connection.meta.client.head_object(
            Bucket=storage.bucket_name,
            Key=file_key,
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {
            "404",
            "NoSuchKey",
            "NotFound",
        }:
            raise UploadedObjectNotFound from exc
        raise StorageOperationError("Could not verify the uploaded file.") from exc
    except BotoCoreError as exc:
        raise StorageOperationError("Could not verify the uploaded file.") from exc
    return {
        "size_bytes": response.get("ContentLength"),
        "file_type": response.get("ContentType"),
    }


def delete_uploaded_object(file_key):
    storage = _storage()
    try:
        storage.delete(file_key)
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError("Could not delete the file from storage.") from exc


def create_download_url(file_key, file_type, file_name, disposition):
    storage = _storage()
    safe_filename = quote(file_name, safe="")
    try:
        return storage.connection.meta.client.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": storage.bucket_name,
                "Key": file_key,
                "ResponseContentType": file_type,
                "ResponseContentDisposition": (
                    f"{disposition}; filename*=UTF-8''{safe_filename}"
                ),
            },
            ExpiresIn=settings.AWS_S3_DOWNLOAD_URL_TTL,
        )
    except (BotoCoreError, ClientError) as exc:
        raise StorageOperationError("Could not create a file access URL.") from exc
