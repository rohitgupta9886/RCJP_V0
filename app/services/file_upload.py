from __future__ import annotations

import uuid
from pathlib import Path
from typing import Tuple

from fastapi import UploadFile

from app.core.config import get_settings

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}

_MAGIC_SIGNATURES = {
    ".pdf": (b"%PDF-",),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
}


class FileUploadError(ValueError):
    """Raised when an uploaded file fails extension, size, or magic-byte verification."""


def validate_magic_bytes(ext: str, content: bytes) -> bool:
    signatures = _MAGIC_SIGNATURES.get(ext.lower())
    if not signatures:
        return False
    return any(content.startswith(sig) for sig in signatures)


async def save_validated_upload(
    file: UploadFile,
    subdir: str = "grievances",
) -> Tuple[str, str]:
    """
    Validate extension, file size, and magic-byte header, then store with a UUID filename
    confined strictly inside settings.UPLOAD_DIR / subdir.
    Returns (relative_storage_path, safe_original_name).
    """
    if not file or not file.filename:
        raise FileUploadError("No file provided.")

    raw_name = Path(file.filename).name
    ext = Path(raw_name).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise FileUploadError("Unsupported file type. Allowed formats: PDF, PNG, JPG, JPEG.")

    settings = get_settings()
    content = await file.read(settings.MAX_UPLOAD_BYTES + 1)
    if len(content) == 0:
        raise FileUploadError("Uploaded file is empty.")
    if len(content) > settings.MAX_UPLOAD_BYTES:
        raise FileUploadError("File exceeds maximum allowed size of 5 MB.")

    if not validate_magic_bytes(ext, content):
        raise FileUploadError("File signature does not match its declared extension.")

    safe_subdir = "".join(ch for ch in subdir if ch.isalnum() or ch in ("_", "-")) or "misc"
    target_dir = (settings.UPLOAD_DIR / safe_subdir).resolve()
    upload_root = settings.UPLOAD_DIR.resolve()
    if not target_dir.is_relative_to(upload_root):
        raise FileUploadError("Invalid upload destination.")
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_filename = f"{uuid.uuid4().hex}{ext}"
    dest = (target_dir / stored_filename).resolve()
    if not dest.is_relative_to(target_dir):
        raise FileUploadError("Invalid target filename.")

    dest.write_bytes(content)
    rel_path = f"{safe_subdir}/{stored_filename}"
    return rel_path, raw_name[:180]


def resolve_safe_upload_path(rel_path: str) -> Path:
    """Resolve a stored relative upload path safely, preventing directory traversal."""
    settings = get_settings()
    upload_root = settings.UPLOAD_DIR.resolve()
    candidate = (upload_root / rel_path).resolve()
    if not candidate.is_relative_to(upload_root):
        raise FileUploadError("Access outside upload directory is forbidden.")
    return candidate
