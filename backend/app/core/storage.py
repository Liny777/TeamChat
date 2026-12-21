"""Private attachment storage (local disk OR MinIO/S3) with Magic-Bytes validation."""
from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException, status

from app.core.config import get_settings

ALLOWED_MIME_TO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
}


@dataclass(frozen=True)
class StoredBlob:
    storage_key: str
    content_type: str
    size_bytes: int
    sha256: str


def detect_image_mime(data: bytes) -> str | None:
    """Verify real image signature via Magic Bytes rather than trusting headers."""
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 3 and data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _use_s3() -> bool:
    s = get_settings()
    return bool(s.s3_endpoint and s.s3_access_key and s.s3_secret_key)


def _s3_client():
    import boto3
    from botocore.client import Config

    s = get_settings()
    return boto3.client(
        "s3",
        endpoint_url=s.s3_endpoint,
        aws_access_key_id=s.s3_access_key,
        aws_secret_access_key=s.s3_secret_key,
        region_name=s.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


_bucket_ready: set[tuple[str, str]] = set()


def _ensure_s3_bucket() -> str:
    from botocore.exceptions import ClientError

    s = get_settings()
    assert s.s3_endpoint is not None
    cache_key = (s.s3_endpoint, s.s3_bucket)
    if cache_key in _bucket_ready:
        return s.s3_bucket
    client = _s3_client()
    try:
        client.head_bucket(Bucket=s.s3_bucket)
    except ClientError:
        client.create_bucket(Bucket=s.s3_bucket)
    _bucket_ready.add(cache_key)
    return s.s3_bucket


def _ensure_storage_root(storage_dir: Path | None = None) -> Path:
    root = (storage_dir or get_settings().storage_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def save_validated_image(
    data: bytes,
    declared_content_type: str | None = None,
    storage_dir: Path | None = None,
) -> StoredBlob:
    settings = get_settings()
    if not data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="附件内容为空",
        )
    if len(data) > settings.max_attachment_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"单张截图不能超过 {settings.max_attachment_bytes // (1024 * 1024)} MB",
        )
    detected = detect_image_mime(data)
    if not detected or detected not in ALLOWED_MIME_TO_EXT:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="仅支持 PNG / JPEG / WebP 图片截图（已按文件头魔数校验）",
        )
    if declared_content_type and declared_content_type.lower() not in (
        detected,
        "application/octet-stream",
    ):
        if not (declared_content_type.lower() == "image/jpg" and detected == "image/jpeg"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"声明的 MIME ({declared_content_type}) 与实际文件头 ({detected}) 不一致",
            )

    ext = ALLOWED_MIME_TO_EXT[detected]
    digest = hashlib.sha256(data).hexdigest()
    raw_name = f"{uuid.uuid4().hex}{ext}"

    if storage_dir is None and _use_s3():
        prefix = settings.s3_key_prefix.strip("/")
        key = f"{prefix}/{raw_name}" if prefix else raw_name
        bucket = _ensure_s3_bucket()
        _s3_client().put_object(
            Bucket=bucket,
            Key=key,
            Body=data,
            ContentType=detected,
            Metadata={"sha256": digest},
        )
    else:
        key = raw_name
        root = _ensure_storage_root(storage_dir)
        dest = (root / key).resolve()
        if dest.parent != root:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="非法存储路径")
        dest.write_bytes(data)

    return StoredBlob(
        storage_key=key,
        content_type=detected,
        size_bytes=len(data),
        sha256=digest,
    )


def read_blob(storage_key: str, storage_dir: Path | None = None) -> bytes:
    if storage_dir is None and _use_s3():
        from botocore.exceptions import ClientError

        bucket = _ensure_s3_bucket()
        try:
            obj = _s3_client().get_object(Bucket=bucket, Key=storage_key)
            return obj["Body"].read()
        except ClientError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="附件文件不存在") from exc

    root = _ensure_storage_root(storage_dir)
    path = (root / storage_key).resolve()
    if path.parent != root or not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="附件文件不存在")
    return path.read_bytes()


def delete_blob(storage_key: str, storage_dir: Path | None = None) -> bool:
    if storage_dir is None and _use_s3():
        bucket = _ensure_s3_bucket()
        _s3_client().delete_object(Bucket=bucket, Key=storage_key)
        return True

    root = _ensure_storage_root(storage_dir)
    path = (root / storage_key).resolve()
    if path.parent != root or not path.exists():
        return False
    path.unlink(missing_ok=True)
    return True


def clear_all_blobs(
    storage_dir: Path | None = None,
    only_keys: Sequence[str] | None = None,
) -> int:
    """Delete ONLY explicitly specified keys on S3/MinIO (review #01).

    Never enumerates or wipes an entire S3 bucket.
    """
    deleted = 0
    if storage_dir is None and _use_s3():
        if not only_keys:
            # Refuse blind whole-bucket deletion on object storage.
            return 0
        bucket = _ensure_s3_bucket()
        client = _s3_client()
        keys = [k for k in dict.fromkeys(only_keys) if k]
        for i in range(0, len(keys), 1000):
            batch = [{"Key": k} for k in keys[i : i + 1000]]
            client.delete_objects(Bucket=bucket, Delete={"Objects": batch})
            deleted += len(batch)
        return deleted

    root = (storage_dir or get_settings().storage_dir).resolve()
    if not root.exists():
        return 0
    if only_keys is not None:
        for key in dict.fromkeys(only_keys):
            path = (root / key).resolve()
            if path.parent == root and path.is_file():
                path.unlink(missing_ok=True)
                deleted += 1
        return deleted
    for child in root.iterdir():
        if child.is_file():
            child.unlink(missing_ok=True)
            deleted += 1
    return deleted


def check_storage_health() -> dict:
    settings = get_settings()
    if _use_s3():
        try:
            bucket = _ensure_s3_bucket()
            return {"backend": "minio", "bucket": bucket, "ready": True}
        except Exception as exc:
            return {"backend": "minio", "bucket": settings.s3_bucket, "ready": False, "error": str(exc)}
    _ensure_storage_root()
    return {"backend": "local", "dir": str(settings.storage_dir), "ready": True}
