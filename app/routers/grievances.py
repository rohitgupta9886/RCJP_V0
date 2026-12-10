from __future__ import annotations

import hmac
import secrets
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    REVIEWER_ROLES,
    hash_identifier,
    rate_limiter,
    role_in,
    sanitize_plain_text,
    verify_csrf_token,
)
from app.core.tasks import enqueue_task, log_grievance_submission_task
from app.core.templates import get_current_user_optional, render_template
from app.models import AuditLog, Grievance, GrievanceStatusLog
from app.schemas.grievances import GrievanceCreateSchema
from app.services.file_upload import FileUploadError, resolve_safe_upload_path, save_validated_upload

router = APIRouter()


def _generate_tracking_code(db: Session) -> str:
    for _ in range(10):
        code = f"GRV-2026-{secrets.token_hex(3).upper()}"
        if not db.query(Grievance.id).filter(Grievance.tracking_code == code).first():
            return code
    return f"GRV-2026-{secrets.token_hex(5).upper()}"


@router.get("/report-case/", tags=["Grievances"])
def report_case_form(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    public_examples = (
        db.query(Grievance)
        .filter(Grievance.is_verified.is_(True), Grievance.is_public_anonymized.is_(True))
        .order_by(Grievance.created_at.desc())
        .limit(5)
        .all()
    )
    return render_template(
        request,
        "grievances/report_case.html",
        {
            "public_examples": public_examples,
            "error": request.query_params.get("error", ""),
            "submitted_code": request.query_params.get("code", ""),
            "submitted_token": request.query_params.get("token", ""),
        },
        user=user,
    )


@router.post("/report-case/", tags=["Grievances"])
async def submit_grievance(
    request: Request,
    csrf_token: str = Form(""),
    reporter_name: str = Form(...),
    reporter_email: str = Form(...),
    reporter_phone: str = Form(""),
    district: str = Form(...),
    exam_name: str = Form(...),
    advertisement_no: str = Form(""),
    recruitment_stage: str = Form(...),
    category: str = Form(...),
    roll_number_masked: str = Form(""),
    description: str = Form(...),
    supporting_doc: Optional[UploadFile] = File(None),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"grievance-submit:{client_ip}", limit=8, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Rate limit exceeded. Please try again later.")

    try:
        validated = GrievanceCreateSchema(
            reporter_name=sanitize_plain_text(reporter_name),
            reporter_email=reporter_email.strip(),
            reporter_phone=sanitize_plain_text(reporter_phone),
            district=sanitize_plain_text(district),
            exam_name=sanitize_plain_text(exam_name),
            advertisement_no=sanitize_plain_text(advertisement_no),
            recruitment_stage=recruitment_stage,
            category=category,
            roll_number_masked=sanitize_plain_text(roll_number_masked),
            description=sanitize_plain_text(description),
        )
    except ValidationError:
        return RedirectResponse(url="/report-case/?error=invalid_fields", status_code=303)

    doc_path = ""
    doc_orig = ""
    if supporting_doc and supporting_doc.filename:
        try:
            doc_path, doc_orig = await save_validated_upload(supporting_doc, subdir="grievances")
        except FileUploadError:
            return RedirectResponse(url="/report-case/?error=invalid_file", status_code=303)

    tracking_code = _generate_tracking_code(db)
    raw_lookup_token = secrets.token_urlsafe(12)

    grievance = Grievance(
        tracking_code=tracking_code,
        lookup_token_hash=hash_identifier(raw_lookup_token),
        user_id=user.id if user else None,
        reporter_name=validated.reporter_name,
        reporter_email=str(validated.reporter_email),
        reporter_phone=validated.reporter_phone,
        district=validated.district,
        exam_name=validated.exam_name,
        advertisement_no=validated.advertisement_no,
        recruitment_stage=validated.recruitment_stage,
        category=validated.category,
        roll_number_masked=validated.roll_number_masked,
        description=validated.description,
        supporting_doc_path=doc_path,
        supporting_doc_original_name=doc_orig,
        status="submitted",
    )
    db.add(grievance)
    db.flush()
    db.add(
        GrievanceStatusLog(
            grievance_id=grievance.id,
            old_status="",
            new_status="submitted",
            changed_by_id=user.id if user else None,
            note="Case submitted via public portal.",
        )
    )
    db.add(
        AuditLog(
            actor_id=user.id if user else None,
            actor_email=str(validated.reporter_email),
            action="grievance_submitted",
            target_type="Grievance",
            target_id=tracking_code,
            details=f"Exam: {validated.exam_name}",
            ip_address=client_ip,
        )
    )
    db.commit()

    enqueue_task(log_grievance_submission_task, tracking_code, validated.exam_name)
    return RedirectResponse(
        url=f"/report-case/?code={tracking_code}&token={raw_lookup_token}",
        status_code=303,
    )


@router.get("/report-case/track", tags=["Grievances"])
def track_grievance(
    request: Request,
    code: str = Query("", max_length=40),
    token: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    clean_code = code.strip().upper()
    clean_token = token.strip()
    grievance = None
    auth_error = ""

    if clean_code:
        client_ip = request.client.host if request.client else "unknown"
        if not rate_limiter.is_allowed(f"grievance-track:{client_ip}", limit=20, window_seconds=300):
            raise HTTPException(status_code=429, detail="Too many tracking lookup attempts.")
        candidate = db.query(Grievance).filter(Grievance.tracking_code == clean_code).first()
        is_reviewer = bool(user and role_in(user.role, REVIEWER_ROLES))
        is_owner = bool(user and candidate and candidate.user_id == user.id)
        token_ok = bool(
            candidate
            and clean_token
            and hmac.compare_digest(candidate.lookup_token_hash, hash_identifier(clean_token))
        )
        if candidate and (is_reviewer or is_owner or token_ok):
            grievance = candidate
        else:
            auth_error = "Invalid tracking code or access token."

    return render_template(
        request,
        "grievances/track_case.html",
        {
            "grievance": grievance,
            "code": clean_code,
            "token": clean_token,
            "auth_error": auth_error,
        },
        user=user,
    )


@router.get("/report-case/{tracking_code}/document", tags=["Grievances"])
def download_grievance_document(
    tracking_code: str,
    request: Request,
    token: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"grievance-doc:{client_ip}", limit=20, window_seconds=300):
        raise HTTPException(status_code=429, detail="Too many document access attempts.")
    user = get_current_user_optional(request, db)
    grievance = db.query(Grievance).filter(Grievance.tracking_code == tracking_code.strip().upper()).first()
    if not grievance or not grievance.supporting_doc_path:
        raise HTTPException(status_code=404, detail="Document not found.")

    is_reviewer = bool(user and role_in(user.role, REVIEWER_ROLES))
    is_owner = bool(user and grievance.user_id == user.id)
    token_ok = bool(token and hmac.compare_digest(grievance.lookup_token_hash, hash_identifier(token.strip())))
    if not (is_reviewer or is_owner or token_ok):
        raise HTTPException(status_code=403, detail="Unauthorized to access supporting document.")

    try:
        path = resolve_safe_upload_path(grievance.supporting_doc_path)
    except FileUploadError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="Stored file missing.")

    return FileResponse(
        path=str(path),
        filename=grievance.supporting_doc_original_name or path.name,
        headers={"X-Content-Type-Options": "nosniff"},
    )
