from __future__ import annotations

import csv
import io
from typing import Dict

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.security import sanitize_csv_cell
from app.models import (
    CourtJudgment,
    Demand,
    Grievance,
    GovernmentOrder,
    GovernmentResponse,
    Membership,
    Memorandum,
    Petition,
    PetitionSignature,
    RecruitmentCase,
)


def get_transparency_dashboard_stats(db: Session) -> Dict[str, int]:
    """
    Query exact live counts from PostgreSQL/SQLite. Never invent statistics.
    """
    cases_tracked = (
        db.query(func.count(RecruitmentCase.id))
        .filter(RecruitmentCase.is_published.is_(True))
        .scalar()
        or 0
    )
    judgments_count = (
        db.query(func.count(CourtJudgment.id))
        .filter(CourtJudgment.is_published.is_(True))
        .scalar()
        or 0
    )
    gos_count = (
        db.query(func.count(GovernmentOrder.id))
        .filter(GovernmentOrder.is_published.is_(True))
        .scalar()
        or 0
    )
    memos_count = (
        db.query(func.count(Memorandum.id))
        .filter(Memorandum.is_published.is_(True))
        .scalar()
        or 0
    )
    verified_grievances = (
        db.query(func.count(Grievance.id))
        .filter(Grievance.is_verified.is_(True))
        .scalar()
        or 0
    )
    published_demands = (
        db.query(func.count(Demand.id))
        .filter(Demand.is_published.is_(True))
        .scalar()
        or 0
    )
    govt_responses = (
        db.query(func.count(GovernmentResponse.id))
        .filter(GovernmentResponse.is_published.is_(True))
        .scalar()
        or 0
    )
    return {
        "recruitment_cases_tracked": cases_tracked,
        "documents_published": judgments_count + gos_count + memos_count,
        "verified_grievances": verified_grievances,
        "published_demands": published_demands,
        "representations_submitted": memos_count,
        "government_responses_received": govt_responses,
    }


def get_admin_analytics(db: Session) -> Dict:
    stats = get_transparency_dashboard_stats(db)
    total_grievances = db.query(func.count(Grievance.id)).scalar() or 0
    total_members = db.query(func.count(Membership.id)).scalar() or 0
    total_petitions = db.query(func.count(Petition.id)).scalar() or 0
    total_signatures = db.query(func.count(PetitionSignature.id)).scalar() or 0

    grievances_by_stage = (
        db.query(Grievance.recruitment_stage, func.count(Grievance.id))
        .group_by(Grievance.recruitment_stage)
        .all()
    )
    grievances_by_category = (
        db.query(Grievance.category, func.count(Grievance.id))
        .group_by(Grievance.category)
        .all()
    )
    members_by_district = (
        db.query(Membership.district, func.count(Membership.id))
        .group_by(Membership.district)
        .order_by(func.count(Membership.id).desc())
        .limit(10)
        .all()
    )
    return {
        **stats,
        "total_grievances": total_grievances,
        "total_members": total_members,
        "total_petitions": total_petitions,
        "total_signatures": total_signatures,
        "grievances_by_stage": [{"stage": s, "count": c} for s, c in grievances_by_stage],
        "grievances_by_category": [{"category": cat, "count": c} for cat, c in grievances_by_category],
        "members_by_district": [{"district": d, "count": c} for d, c in members_by_district],
    }


def export_grievances_csv(db: Session) -> str:
    """Export anonymized grievance records safely with CSV formula-injection neutralization."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        [
            "Tracking Code",
            "Exam Name",
            "Advertisement No",
            "Stage",
            "Category",
            "District",
            "Status",
            "Verified",
            "Created At",
        ]
    )
    rows = db.query(Grievance).order_by(Grievance.created_at.desc()).all()
    for g in rows:
        writer.writerow(
            [
                sanitize_csv_cell(g.tracking_code),
                sanitize_csv_cell(g.exam_name),
                sanitize_csv_cell(g.advertisement_no),
                sanitize_csv_cell(g.recruitment_stage),
                sanitize_csv_cell(g.category),
                sanitize_csv_cell(g.district),
                sanitize_csv_cell(g.status),
                "Yes" if g.is_verified else "No",
                g.created_at.isoformat() if g.created_at else "",
            ]
        )
    return output.getvalue()
