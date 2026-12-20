"""Private attachment storage with Magic-Bytes validation (PNG/JPEG/WebP, <= 8 MB)."""
from __future__ import annotations

import hashlib
import uuid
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
        # Allow image/jpg alias for jpeg
        if not (declared_content_type.lower() == "image/jpg" and detected == "image/jpeg"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail=f"声明的 MIME ({declared_content_type}) 与实际文件头 ({detected}) 不一致",
            )

    ext = ALLOWED_MIME_TO_EXT[detected]
    digest = hashlib.sha256(data).hexdigest()
    key = f"{uuid.uuid4().hex}{ext}"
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
    root = _ensure_storage_root(storage_dir)
    path = (root / storage_key).resolve()
    if path.parent != root or not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="附件文件不存在")
    return path.read_bytes()


def delete_blob(storage_key: str, storage_dir: Path | None = None) -> bool:
    root = _ensure_storage_root(storage_dir)
    path = (root / storage_key).resolve()
    if path.parent != root or not path.exists():
        return False
    path.unlink(missing_ok=True)
    return True
