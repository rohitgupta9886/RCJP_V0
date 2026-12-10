from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models import CourtJudgment, GovernmentOrder, RecruitmentCase
from app.schemas.education import MigrationSimulationRequest
from app.services.analytics import get_transparency_dashboard_stats
from app.services.migration_sim import CandidateInput, simulate_merit_migration

router = APIRouter(prefix="/api/v1", tags=["API v1"])


@router.get("/stats")
def api_transparency_stats(db: Session = Depends(get_db)):
    return get_transparency_dashboard_stats(db)


@router.get("/cases")
def api_cases(db: Session = Depends(get_db)):
    cases = (
        db.query(RecruitmentCase)
        .filter(RecruitmentCase.is_published.is_(True))
        .order_by(RecruitmentCase.verified_update_date.desc())
        .all()
    )
    return [
        {
            "slug": c.slug,
            "exam_name": c.exam_name,
            "advertisement_no": c.advertisement_no,
            "recruitment_year": c.recruitment_year,
            "stage": c.stage,
            "appeal_status": c.appeal_status,
            "verified_update_date": c.verified_update_date.isoformat(),
        }
        for c in cases
    ]


@router.get("/judgments")
def api_judgments(db: Session = Depends(get_db)):
    rows = (
        db.query(CourtJudgment)
        .filter(CourtJudgment.is_published.is_(True))
        .order_by(CourtJudgment.judgment_date.desc())
        .all()
    )
    return [
        {
            "slug": j.slug,
            "court": j.court,
            "case_number": j.case_number,
            "title_en": j.title_en,
            "judgment_date": j.judgment_date.isoformat(),
            "is_disputed_or_pending_appeal": j.is_disputed_or_pending_appeal,
        }
        for j in rows
    ]


@router.get("/government-orders")
def api_government_orders(db: Session = Depends(get_db)):
    rows = (
        db.query(GovernmentOrder)
        .filter(GovernmentOrder.is_published.is_(True))
        .order_by(GovernmentOrder.issue_date.desc())
        .all()
    )
    return [
        {
            "slug": o.slug,
            "authority": o.authority,
            "order_number": o.order_number,
            "issue_date": o.issue_date.isoformat(),
            "title_en": o.title_en,
        }
        for o in rows
    ]


@router.post("/simulate-migration")
def api_simulate_migration(payload: MigrationSimulationRequest):
    candidates = [
        CandidateInput(
            name=c.name,
            category=c.category,
            marks=c.marks,
            used_relaxation=c.used_relaxation,
            relaxation_type=c.relaxation_type,
        )
        for c in payload.candidates
    ]
    out = simulate_merit_migration(
        open_cutoff=payload.open_cutoff,
        candidates=candidates,
        open_vacancies=payload.open_vacancies,
    )
    return asdict(out)
