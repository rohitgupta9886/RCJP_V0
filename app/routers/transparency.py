from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.templates import get_current_user_optional, render_template
from app.models import CourtJudgment, GovernmentOrder, RecruitmentCase

router = APIRouter()


@router.get("/case-tracker/", tags=["Transparency"])
def case_tracker(
    request: Request,
    q: str = Query("", max_length=120),
    year: str = Query("", max_length=10),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    query = db.query(RecruitmentCase).filter(RecruitmentCase.is_published.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                RecruitmentCase.exam_name.ilike(like),
                RecruitmentCase.advertisement_no.ilike(like),
                RecruitmentCase.dispute_summary_en.ilike(like),
            )
        )
    if year.strip().isdigit():
        query = query.filter(RecruitmentCase.recruitment_year == int(year.strip()))

    cases = query.order_by(RecruitmentCase.verified_update_date.desc()).all()
    if request.headers.get("HX-Request"):
        return render_template(request, "transparency/_case_list.html", {"cases": cases}, user=user)
    return render_template(
        request,
        "transparency/case_tracker.html",
        {"cases": cases, "q": q, "year": year},
        user=user,
    )


@router.get("/case-tracker/{slug}", tags=["Transparency"])
def case_detail(slug: str, request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    case = (
        db.query(RecruitmentCase)
        .filter(RecruitmentCase.slug == slug, RecruitmentCase.is_published.is_(True))
        .first()
    )
    if not case:
        raise HTTPException(status_code=404, detail="Recruitment case not found.")
    return render_template(request, "transparency/case_detail.html", {"case": case}, user=user)


@router.get("/judgments/", tags=["Transparency"])
def judgments_library(
    request: Request,
    court: str = Query("", max_length=80),
    q: str = Query("", max_length=120),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    query = db.query(CourtJudgment).filter(CourtJudgment.is_published.is_(True))
    if court.strip():
        query = query.filter(CourtJudgment.court.ilike(f"%{court.strip()}%"))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                CourtJudgment.title_en.ilike(like),
                CourtJudgment.case_number.ilike(like),
                CourtJudgment.summary_en.ilike(like),
            )
        )
    judgments = query.order_by(CourtJudgment.judgment_date.desc()).all()
    return render_template(
        request,
        "transparency/judgments.html",
        {"judgments": judgments, "court": court, "q": q},
        user=user,
    )


@router.get("/government-orders/", tags=["Transparency"])
def government_orders_library(
    request: Request,
    q: str = Query("", max_length=120),
    db: Session = Depends(get_db),
):
    user = get_current_user_optional(request, db)
    query = db.query(GovernmentOrder).filter(GovernmentOrder.is_published.is_(True))
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                GovernmentOrder.title_en.ilike(like),
                GovernmentOrder.order_number.ilike(like),
                GovernmentOrder.authority.ilike(like),
            )
        )
    orders = query.order_by(GovernmentOrder.issue_date.desc()).all()
    return render_template(
        request,
        "transparency/government_orders.html",
        {"orders": orders, "q": q},
        user=user,
    )
