from __future__ import annotations

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import sanitize_plain_text, verify_csrf_token
from app.core.templates import get_current_user_optional, render_template
from app.models import LegalArticle, LegalFAQ
from app.services.migration_sim import CandidateInput, simulate_merit_migration

router = APIRouter()


@router.get("/understand-migration/", tags=["Education"])
def understand_migration(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    default_sim = simulate_merit_migration()
    return render_template(
        request,
        "education/understand_migration.html",
        {"sim": default_sim},
        user=user,
    )


@router.post("/understand-migration/simulate", tags=["Education"])
def simulate_migration_htmx(
    request: Request,
    db: Session = Depends(get_db),
    csrf_token: str = Form(""),
    open_cutoff: float = Form(110.0),
    open_vacancies: int = Form(3),
    cand_b_marks: float = Form(125.0),
    cand_b_relax: str = Form("none"),
    cand_c_marks: float = Form(118.0),
    cand_c_relax: str = Form("none"),
    cand_d_marks: float = Form(105.0),
    custom_name: str = Form(""),
    custom_cat: str = Form("EWS"),
    custom_marks: float = Form(112.0),
    custom_relax: str = Form("none"),
):
    if not verify_csrf_token(request.cookies.get("rcjp_csrf"), csrf_token):
        raise HTTPException(status_code=403, detail="Invalid CSRF token.")
    user = get_current_user_optional(request, db)
    open_cutoff = max(0.0, min(2000.0, open_cutoff))
    open_vacancies = max(1, min(50, open_vacancies))

    candidates = [
        CandidateInput(name="Candidate A", category="General", marks=open_cutoff),
        CandidateInput(
            name="Candidate B",
            category="OBC",
            marks=max(0.0, min(2000.0, cand_b_marks)),
            used_relaxation=cand_b_relax != "none",
            relaxation_type=cand_b_relax if cand_b_relax in {"none", "fee_only", "age_or_qualifying_marks"} else "none",
        ),
        CandidateInput(
            name="Candidate C",
            category="SC",
            marks=max(0.0, min(2000.0, cand_c_marks)),
            used_relaxation=cand_c_relax != "none",
            relaxation_type=cand_c_relax if cand_c_relax in {"none", "fee_only", "age_or_qualifying_marks"} else "none",
        ),
        CandidateInput(
            name="Candidate D",
            category="ST",
            marks=max(0.0, min(2000.0, cand_d_marks)),
        ),
    ]
    clean_custom = sanitize_plain_text(custom_name)
    if clean_custom:
        cat = custom_cat if custom_cat in {"General", "OBC", "SC", "ST", "EWS"} else "EWS"
        candidates.append(
            CandidateInput(
                name=clean_custom[:50],
                category=cat,
                marks=max(0.0, min(2000.0, custom_marks)),
                used_relaxation=custom_relax != "none",
                relaxation_type=custom_relax if custom_relax in {"none", "fee_only", "age_or_qualifying_marks"} else "none",
            )
        )

    sim = simulate_merit_migration(
        open_cutoff=open_cutoff,
        candidates=candidates,
        open_vacancies=open_vacancies,
    )
    if request.headers.get("HX-Request"):
        return render_template(request, "education/_simulator_result.html", {"sim": sim}, user=user)
    return render_template(request, "education/understand_migration.html", {"sim": sim}, user=user)


@router.get("/know-the-law/", tags=["Education"])
def know_the_law(request: Request, db: Session = Depends(get_db)):
    user = get_current_user_optional(request, db)
    articles = (
        db.query(LegalArticle)
        .filter(LegalArticle.is_published.is_(True))
        .order_by(LegalArticle.display_order.asc())
        .all()
    )
    faqs = (
        db.query(LegalFAQ)
        .filter(LegalFAQ.is_published.is_(True))
        .order_by(LegalFAQ.display_order.asc())
        .all()
    )
    return render_template(
        request,
        "education/know_the_law.html",
        {"articles": articles, "faqs": faqs},
        user=user,
    )
