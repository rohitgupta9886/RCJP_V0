import io
import pytest
from fastapi import UploadFile

from app.core.config import get_settings
from app.services.file_upload import FileUploadError, resolve_safe_upload_path, save_validated_upload


@pytest.mark.asyncio
async def test_valid_pdf_upload_and_path_traversal_defense(tmp_path):
    settings = get_settings()
    orig = settings.UPLOAD_DIR
    settings.UPLOAD_DIR = tmp_path
    try:
        pdf_file = UploadFile(filename="../../evil_name.pdf", file=io.BytesIO(b"%PDF-1.4\n1 0 obj\n%%EOF"))
        rel_path, safe_name = await save_validated_upload(pdf_file, subdir="grievances")
        assert rel_path.startswith("grievances/")
        assert safe_name == "evil_name.pdf"
        resolved = resolve_safe_upload_path(rel_path)
        assert resolved.is_file()

        with pytest.raises(FileUploadError):
            resolve_safe_upload_path("../../etc/passwd")
    finally:
        settings.UPLOAD_DIR = orig


@pytest.mark.asyncio
async def test_rejects_magic_byte_spoofing_and_disallowed_extensions(tmp_path):
    settings = get_settings()
    orig = settings.UPLOAD_DIR
    settings.UPLOAD_DIR = tmp_path
    try:
        spoofed = UploadFile(filename="payload.pdf", file=io.BytesIO(b"MZ\x90\x00ThisIsAnExe"))
        with pytest.raises(FileUploadError):
            await save_validated_upload(spoofed)

        html_file = UploadFile(filename="xss.html", file=io.BytesIO(b"<script>alert(1)</script>"))
        with pytest.raises(FileUploadError):
            await save_validated_upload(html_file)
    finally:
        settings.UPLOAD_DIR = orig
