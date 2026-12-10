from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import (
    UserRole,
    create_session_token,
    hash_password,
    needs_password_rehash,
    rate_limiter,
    sanitize_plain_text,
    sign_member_code,
    verify_csrf_token,
    verify_member_signature,
    verify_password,
)
from app.core.templates import get_current_user_optional, render_template
from app.models import AuditLog, Membership, User
from app.schemas.auth import LoginSchema, MembershipCreateSchema, RegisterSchema
from app.services.membership_card import (
    build_verification_payload,
    generate_membership_card_pdf,
    generate_qr_data_uri,
)

router = APIRouter()


def _set_session_cookie(response: Response, user: User) -> None:
    settings = get_settings()
    token = create_session_token(user.id, user.role, user.session_nonce)
    response.set_cookie(
        key="rcjp_session",
        value=token,
        max_age=settings.SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
    )


def _generate_member_code(db: Session) -> str:
    count = db.query(Membership).count() + 1
    for offset in range(25):
        candidate = f"RCJP-UP-2026-{count + offset:05d}"
        if not db.query(Membership.id).filter(Membership.member_code == candidate).first():
            return candidate
    return f"RCJP-UP-2026-{secrets.token_hex(4).upper()}"


@router.get("/accounts/login/", tags=["Accounts"])
def login_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/membership/", status_code=303)
    return render_template(
        request,
        "accounts/login.html",
        {"error": request.query_params.get("error", "")},
        user=None,
    )


@router.post("/accounts/login/", tags=["Accounts"])
def login_submit(
    request: Request,
    csrf_token: str = Form(""),
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"login:{client_ip}", limit=15, window_seconds=300):
        raise HTTPException(status_code=429, detail="Too many login attempts. Please wait 5 minutes.")

    try:
        creds = LoginSchema(email=email.strip().lower(), password=password)
    except ValidationError:
        return RedirectResponse(url="/accounts/login/?error=invalid_credentials", status_code=303)

    user = db.query(User).filter(User.email == str(creds.email).lower()).first()
    now = datetime.now(timezone.utc)
    if user and user.locked_until:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            return RedirectResponse(url="/accounts/login/?error=account_locked", status_code=303)

    if not user or not user.is_active or not verify_password(creds.password, user.password_hash):
        if user:
            user.failed_login_attempts += 1
            if user.failed_login_attempts >= 5:
                user.locked_until = now + timedelta(minutes=15)
            db.commit()
        return RedirectResponse(url="/accounts/login/?error=invalid_credentials", status_code=303)

    user.failed_login_attempts = 0
    user.locked_until = None
    user.session_nonce = secrets.token_hex(16)
    if needs_password_rehash(user.password_hash):
        user.password_hash = hash_password(creds.password)
    db.add(
        AuditLog(
            actor_id=user.id,
            actor_email=user.email,
            action="user_login",
            target_type="User",
            target_id=str(user.id),
            ip_address=client_ip,
        )
    )
    db.commit()

    resp = RedirectResponse(url="/", status_code=303)
    _set_session_cookie(resp, user)
    return resp


@router.get("/accounts/register/", tags=["Accounts"])
def register_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    if user:
        return RedirectResponse(url="/", status_code=303)
    return render_template(
        request,
        "accounts/register.html",
        {"error": request.query_params.get("error", "")},
        user=None,
    )


@router.post("/accounts/register/", tags=["Accounts"])
def register_submit(
    request: Request,
    csrf_token: str = Form(""),
    full_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    phone: str = Form(""),
    district: str = Form(""),
    preferred_language: str = Form("en"),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"register:{client_ip}", limit=10, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Too many registrations from this IP.")

    try:
        data = RegisterSchema(
            full_name=sanitize_plain_text(full_name),
            email=email.strip().lower(),
            password=password,
            phone=sanitize_plain_text(phone),
            district=sanitize_plain_text(district),
            preferred_language=preferred_language if preferred_language in ("en", "hi") else "en",
        )
    except ValidationError:
        return RedirectResponse(url="/accounts/register/?error=invalid_input", status_code=303)

    new_user = User(
        email=str(data.email).lower(),
        full_name=data.full_name,
        password_hash=hash_password(data.password),
        role=UserRole.ASPIRANT.value,  # Never trust client-supplied role
        phone=data.phone,
        district=data.district,
        preferred_language=data.preferred_language,
        session_nonce=secrets.token_hex(16),
    )
    db.add(new_user)
    try:
        db.commit()
        db.refresh(new_user)
    except IntegrityError:
        db.rollback()
        return RedirectResponse(url="/accounts/register/?error=email_exists", status_code=303)

    resp = RedirectResponse(url="/membership/", status_code=303)
    _set_session_cookie(resp, new_user)
    return resp


@router.post("/accounts/logout/", tags=["Accounts"])
def logout_submit(request: Request, csrf_token: str = Form(""), db: Session = Depends(get_db)):
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    user = get_current_user_optional(request, db)
    if user:
        user.session_nonce = secrets.token_hex(16)
        db.commit()
    resp = RedirectResponse(url="/", status_code=303)
    resp.delete_cookie("rcjp_session")
    return resp


@router.get("/membership/", tags=["Membership"])
def membership_page(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    existing_membership = None
    if user:
        existing_membership = db.query(Membership).filter(Membership.user_id == user.id).first()
    return render_template(
        request,
        "accounts/membership.html",
        {
            "existing_membership": existing_membership,
            "error": request.query_params.get("error", ""),
        },
        user=user,
    )


@router.post("/membership/", tags=["Membership"])
def membership_submit(
    request: Request,
    csrf_token: str = Form(""),
    full_name: str = Form(...),
    guardian_name: str = Form(""),
    email: str = Form(...),
    phone: str = Form(...),
    district: str = Form(...),
    tehsil_or_block: str = Form(""),
    category_interest: str = Form("OBC"),
    membership_tier: str = Form("Member"),
    legal_disclaimer_accepted: bool = Form(False),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"membership:{client_ip}", limit=10, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Rate limit exceeded.")

    try:
        data = MembershipCreateSchema(
            full_name=sanitize_plain_text(full_name),
            guardian_name=sanitize_plain_text(guardian_name),
            email=email.strip().lower(),
            phone=sanitize_plain_text(phone),
            district=sanitize_plain_text(district),
            tehsil_or_block=sanitize_plain_text(tehsil_or_block),
            category_interest=category_interest,
            membership_tier=membership_tier,
            legal_disclaimer_accepted=legal_disclaimer_accepted,
        )
    except ValidationError:
        return RedirectResponse(url="/membership/?error=invalid_input", status_code=303)

    if not data.legal_disclaimer_accepted:
        return RedirectResponse(url="/membership/?error=disclaimer_required", status_code=303)

    member_code = _generate_member_code(db)
    card_sig = sign_member_code(member_code, purpose="card")
    membership = Membership(
        user_id=user.id if user else None,
        member_code=member_code,
        full_name=data.full_name,
        guardian_name=data.guardian_name,
        email=str(data.email).lower(),
        phone=data.phone,
        district=data.district,
        tehsil_or_block=data.tehsil_or_block,
        category_interest=data.category_interest,
        membership_tier=data.membership_tier,
        status="verified",
        legal_disclaimer_accepted=True,
        signature_hmac=card_sig,
        verified_at=datetime.now(timezone.utc),
    )
    db.add(membership)
    try:
        if user and user.role == UserRole.ASPIRANT.value:
            user.role = UserRole.MEMBER.value
        db.commit()
    except IntegrityError:
        db.rollback()
        return RedirectResponse(url="/membership/?error=email_exists", status_code=303)

    return RedirectResponse(url=f"/membership/card/{member_code}?sig={card_sig}", status_code=303)


def _authorize_card_access(member: Membership, user: User | None, sig: str) -> bool:
    if user and member.user_id and user.id == member.user_id:
        return True
    if user and user.role in {UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value}:
        return True
    return verify_member_signature(member.member_code, sig, purpose="card")


@router.get("/membership/card/{member_code}", tags=["Membership"])
def view_membership_card(
    member_code: str,
    request: Request,
    sig: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    member = db.query(Membership).filter(Membership.member_code == member_code.strip().upper()).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membership ID not found.")
    if not _authorize_card_access(member, user, sig):
        raise HTTPException(status_code=403, detail="Unauthorized to view this digital membership card.")

    base_url = str(request.base_url).rstrip("/")
    verify_url = build_verification_payload(member.member_code, base_url=base_url)
    verify_sig = sign_member_code(member.member_code, purpose="verify")
    qr_uri = generate_qr_data_uri(verify_url)
    return render_template(
        request,
        "accounts/membership_card.html",
        {
            "member": member,
            "qr_uri": qr_uri,
            "verify_url": verify_url,
            "sig": member.signature_hmac,
            "verify_sig": verify_sig,
        },
        user=user,
    )


@router.get("/membership/card/{member_code}/pdf", tags=["Membership"])
def download_membership_card_pdf(
    member_code: str,
    request: Request,
    sig: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    member = db.query(Membership).filter(Membership.member_code == member_code.strip().upper()).first()
    if not member:
        raise HTTPException(status_code=404, detail="Membership ID not found.")
    if not _authorize_card_access(member, user, sig):
        raise HTTPException(status_code=403, detail="Unauthorized to download this membership card.")

    base_url = str(request.base_url).rstrip("/")
    verify_url = build_verification_payload(member.member_code, base_url=base_url)
    pdf_bytes = generate_membership_card_pdf(
        member_code=member.member_code,
        full_name=member.full_name,
        district=member.district,
        category_interest=member.category_interest,
        membership_tier=member.membership_tier,
        status=member.status,
        issued_at=member.created_at,
        verify_url=verify_url,
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{member.member_code}.pdf"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/membership/verify/{member_code}", tags=["Membership"])
def verify_membership_qr(
    member_code: str,
    request: Request,
    sig: str = Query("", max_length=64),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    clean_code = member_code.strip().upper()
    member = db.query(Membership).filter(Membership.member_code == clean_code).first()
    is_valid = bool(member and verify_member_signature(clean_code, sig, purpose="verify"))
    return render_template(
        request,
        "accounts/verify_member.html",
        {"member": member if is_valid else None, "is_valid": is_valid, "member_code": clean_code},
        user=user,
    )
