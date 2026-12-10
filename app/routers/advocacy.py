from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import (
    hash_identifier,
    rate_limiter,
    sanitize_plain_text,
    verify_csrf_token,
)
from app.core.templates import get_current_user_optional, render_template
from app.models import Demand, GovernmentResponse, Memorandum, Petition, PetitionSignature
from app.schemas.advocacy import PetitionSignSchema

router = APIRouter()


@router.get("/demands/", tags=["Advocacy"])
def demands_portal(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    demands = (
        db.query(Demand)
        .filter(Demand.is_published.is_(True))
        .order_by(Demand.demand_number.asc())
        .all()
    )
    memorandums = (
        db.query(Memorandum)
        .filter(Memorandum.is_published.is_(True))
        .order_by(Memorandum.submission_date.desc())
        .all()
    )
    responses = (
        db.query(GovernmentResponse)
        .filter(GovernmentResponse.is_published.is_(True))
        .order_by(GovernmentResponse.response_date.desc())
        .all()
    )
    return render_template(
        request,
        "advocacy/demands.html",
        {
            "demands": demands,
            "memorandums": memorandums,
            "responses": responses,
        },
        user=user,
    )


@router.post("/demands/{demand_id}/support", tags=["Advocacy"])
def support_demand(
    demand_id: int,
    request: Request,
    csrf_token: str = Form(""),
    db: Session = Depends(get_db),
):
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"demand-support:{client_ip}:{demand_id}", limit=3, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Rate limit exceeded for supporting this demand.")
    demand = db.query(Demand).filter(Demand.id == demand_id, Demand.is_published.is_(True)).first()
    if not demand:
        raise HTTPException(status_code=404, detail="Demand not found.")
    demand.support_count += 1
    db.commit()
    return RedirectResponse(url="/demands/?supported=1", status_code=303)


@router.get("/petitions/", tags=["Advocacy"])
def petitions_list(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    petitions = db.query(Petition).order_by(Petition.created_at.desc()).all()
    counts = dict(
        db.query(PetitionSignature.petition_id, func.count(PetitionSignature.id))
        .group_by(PetitionSignature.petition_id)
        .all()
    )
    return render_template(
        request,
        "advocacy/petitions.html",
        {"petitions": petitions, "sig_counts": counts},
        user=user,
    )


@router.get("/petitions/{slug}", tags=["Advocacy"])
def petition_detail(slug: str, request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    petition = db.query(Petition).filter(Petition.slug == slug).first()
    if not petition:
        raise HTTPException(status_code=404, detail="Petition not found.")
    sig_count = (
        db.query(func.count(PetitionSignature.id))
        .filter(PetitionSignature.petition_id == petition.id)
        .scalar()
        or 0
    )
    recent_sigs = (
        db.query(PetitionSignature)
        .filter(PetitionSignature.petition_id == petition.id)
        .order_by(PetitionSignature.created_at.desc())
        .limit(12)
        .all()
    )
    return render_template(
        request,
        "advocacy/petition_detail.html",
        {
            "petition": petition,
            "sig_count": sig_count,
            "recent_sigs": recent_sigs,
            "signed": request.query_params.get("signed") == "1",
            "error": request.query_params.get("error", ""),
        },
        user=user,
    )


@router.post("/petitions/{slug}/sign", tags=["Advocacy"])
def sign_petition(
    slug: str,
    request: Request,
    csrf_token: str = Form(""),
    signer_name: str = Form(...),
    email: str = Form(...),
    district: str = Form(...),
    comment: str = Form(""),
    consent_confirmed: bool = Form(False),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")

    petition = db.query(Petition).filter(Petition.slug == slug).first()
    if not petition:
        raise HTTPException(status_code=404, detail="Petition not found.")
    if not petition.is_open:
        raise HTTPException(status_code=400, detail="This petition is closed.")

    client_ip = request.client.host if request.client else "unknown"
    if not rate_limiter.is_allowed(f"petition-sign:{client_ip}", limit=10, window_seconds=3600):
        raise HTTPException(status_code=429, detail="Too many petition requests. Please try again later.")

    try:
        validated = PetitionSignSchema(
            signer_name=sanitize_plain_text(signer_name),
            email=email.strip(),
            district=sanitize_plain_text(district),
            comment=sanitize_plain_text(comment),
            consent_confirmed=consent_confirmed,
        )
    except ValidationError:
        return RedirectResponse(url=f"/petitions/{slug}?error=invalid_input", status_code=303)

    if not validated.consent_confirmed:
        return RedirectResponse(url=f"/petitions/{slug}?error=consent_required", status_code=303)

    sig = PetitionSignature(
        petition_id=petition.id,
        signer_name=validated.signer_name,
        district=validated.district,
        email_hash=hash_identifier(validated.email),
        comment=validated.comment,
        consent_confirmed=True,
    )
    db.add(sig)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return RedirectResponse(url=f"/petitions/{slug}?error=already_signed", status_code=303)

    return RedirectResponse(url=f"/petitions/{slug}?signed=1", status_code=303)
