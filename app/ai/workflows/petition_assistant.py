from __future__ import annotations

import io
import textwrap
import uuid
from datetime import date, datetime, timezone
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from sqlalchemy.orm import Session

from app.ai.checkpointer import SQLAlchemyCheckpointSaver
from app.ai.providers import ModelProviderService, ProviderError, ProviderNotConfiguredError
from app.ai.rag.retrieval import retrieve_verified_chunks
from app.core.database import SessionLocal
from app.core.security import sanitize_plain_text
from app.models import Demand, Memorandum
from app.models.ai import AIAnalysisReport, AIApproval


def build_memorandum_pdf_bytes(
    *,
    title: str,
    addressed_to: str,
    summary_en: str,
    summary_hi: str,
    demands: List[Dict[str, str]],
    legal_refs: List[Dict[str, str]],
    version: int = 1,
) -> bytes:
    """Generate a clean institutional Memorandum PDF using ReportLab without fabricating endorsements."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    width, height = A4
    y = height - 48

    def _draw_wrapped(text: str, font: str = "Helvetica", size: int = 10, indent: int = 44, max_chars: int = 92) -> None:
        nonlocal y
        c.setFont(font, size)
        clean = sanitize_plain_text(text).encode("latin-1", errors="replace").decode("latin-1")
        for paragraph in clean.split("\n"):
            lines = textwrap.wrap(paragraph, width=max_chars) or [""]
            for line in lines:
                if y < 56:
                    c.showPage()
                    y = height - 48
                    c.setFont(font, size)
                c.drawString(indent, y, line)
                y -= size + 4

    c.setFillColor(colors.HexColor("#142B4A"))
    c.rect(0, height - 64, width, 64, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 14)
    c.drawString(44, height - 30, "RESERVED CATEGORY JANTA PARTY | EWS - OBC - SC - ST")
    c.setFont("Helvetica", 9)
    c.drawString(44, height - 48, f"Public-Interest Memorandum (Draft Version v{version}) | Non-fabricated Verified Record")

    y = height - 90
    c.setFillColor(colors.HexColor("#202B3C"))
    _draw_wrapped(f"Title: {title}", font="Helvetica-Bold", size=12)
    if addressed_to:
        _draw_wrapped(f"Addressed To: {addressed_to}", font="Helvetica-Bold", size=10)
    y -= 6

    _draw_wrapped("Summary:", font="Helvetica-Bold", size=10)
    _draw_wrapped(summary_en or "Formal memorandum summarizing verified platform demands and applicable legal references.", size=10)
    y -= 6

    if demands:
        _draw_wrapped("Approved Organizational Demands:", font="Helvetica-Bold", size=10)
        for idx, d in enumerate(demands, start=1):
            _draw_wrapped(f"{idx}. {d.get('title', '')}: {d.get('description', '')}", indent=52, size=9, max_chars=88)
        y -= 6

    if legal_refs:
        _draw_wrapped("Verified Legal & Statutory References:", font="Helvetica-Bold", size=10)
        for ref in legal_refs:
            _draw_wrapped(f"- {ref.get('title', '')} ({ref.get('url', '')})", indent=52, size=9, max_chars=88)

    if summary_hi:
        y -= 6
        _draw_wrapped("Hindi Summary Recorded in Platform DB (UTF-8 saved in JSON/DB; Latin fallback here):", font="Helvetica-Bold", size=9)
        _draw_wrapped(summary_hi, indent=52, size=9)

    c.save()
    return buf.getvalue()


class PetitionAssistantState(TypedDict, total=False):
    execution_id: str
    thread_id: str
    user_id: Optional[int]
    topic: str
    addressed_to: str
    version: int
    demands: List[Dict[str, str]]
    legal_refs: List[Dict[str, str]]
    draft_en: str
    draft_hi: str
    short_summary: str
    submission_status: str
    report_id: Optional[int]
    approval_decision: str
    reviewer_id: Optional[int]
    reviewer_notes: str
    provider_used: str
    status: str
    trace_steps: List[str]


class PetitionAssistantGraph:
    """
    Phase 6B: AI Petition & Memorandum Assistant.
    Organizes approved demands + verified legal citations, drafts Hindi/English memorandums,
    generates downloadable PDFs, and requires admin approval before publishing.
    Never fabricates signatures, endorsements, support counts, or government acknowledgments.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session] = SessionLocal,
        provider_service: Optional[ModelProviderService] = None,
    ) -> None:
        self.session_factory = session_factory
        self.provider_service = provider_service or ModelProviderService()
        self.checkpointer = SQLAlchemyCheckpointSaver(session_factory=session_factory)
        self.graph = self._build_graph()

    def _build_graph(self):
        b = StateGraph(PetitionAssistantState)
        b.add_node("gather_demands_and_law", self._gather_demands_and_law)
        b.add_node("draft_memorandum", self._draft_memorandum)
        b.add_node("save_versioned_draft", self._save_versioned_draft)
        b.add_node("human_review", self._human_review)
        b.add_node("publish_or_reject", self._publish_or_reject)

        b.add_edge(START, "gather_demands_and_law")
        b.add_edge("gather_demands_and_law", "draft_memorandum")
        b.add_edge("draft_memorandum", "save_versioned_draft")
        b.add_edge("save_versioned_draft", "human_review")
        b.add_edge("human_review", "publish_or_reject")
        b.add_edge("publish_or_reject", END)
        return b.compile(checkpointer=self.checkpointer)

    def _gather_demands_and_law(self, state: PetitionAssistantState) -> Dict[str, Any]:
        db = self.session_factory()
        steps = list(state.get("trace_steps", []))
        try:
            demands_rows = (
                db.query(Demand)
                .filter(Demand.is_published.is_(True))
                .order_by(Demand.demand_number.asc())
                .all()
            )
            demands = [{"title": d.title_en, "title_hi": d.title_hi, "description": d.summary_en} for d in demands_rows]
            refs = retrieve_verified_chunks(
                db,
                query=state.get("topic") or "UPPSC merit migration demand 1994 Act",
                execution_id=state.get("execution_id", ""),
                top_k=5,
                provider_service=self.provider_service,
            )
            legal_refs = [
                {"title": r["title"], "case_number": r.get("case_number", ""), "url": r.get("official_url", "")}
                for r in refs
            ]
        finally:
            db.close()

        steps.append(f"gather_demands_and_law:demands={len(demands)}:refs={len(legal_refs)}")
        return {"demands": demands, "legal_refs": legal_refs, "trace_steps": steps}

    def _draft_memorandum(self, state: PetitionAssistantState) -> Dict[str, Any]:
        topic = state.get("topic") or "UPPSC Merit Migration & Reservation Transparency Memorandum"
        addressed_to = state.get("addressed_to") or "Competent Recruitment Authority / State Government"
        demands = state.get("demands", [])
        refs = state.get("legal_refs", [])
        steps = list(state.get("trace_steps", []))

        draft_en = (
            f"Memorandum: {topic}\nTo: {addressed_to}\n\n"
            f"This public-interest memorandum consolidates {len(demands)} published demand(s) of the Reserved Category Janta Party "
            f"and {len(refs)} verified legal/document reference(s). Zero unverified signature or endorsement counts are claimed."
        )
        draft_hi = (
            f"ज्ञापन: {topic}\nसेवा में: {addressed_to}\n\n"
            f"यह जनहित ज्ञापन {len(demands)} प्रकाशित मांगों एवं {len(refs)} सत्यापित कानूनी संदर्भों पर आधारित है।"
        )
        short_summary = f"{topic} — {len(demands)} approved demand(s), {len(refs)} verified legal reference(s)."
        provider_used = "template_structured"

        try:
            res = self.provider_service.invoke_chat(
                [
                    SystemMessage(
                        content=(
                            "Draft a respectful formal public-interest memorandum grounded ONLY in the listed demands and verified legal references. "
                            "Do NOT fabricate signature totals, endorsements, or official acknowledgments."
                        )
                    ),
                    HumanMessage(
                        content=f"Topic: {topic}\nTo: {addressed_to}\nDemands: {demands[:6]}\nLegal Refs: {refs}"
                    ),
                ],
                tier="complex",
            )
            draft_en = res.content
            provider_used = res.provider
        except (ProviderNotConfiguredError, ProviderError):
            pass

        steps.append(f"draft_memorandum:{provider_used}")
        return {
            "draft_en": draft_en,
            "draft_hi": draft_hi,
            "short_summary": short_summary,
            "provider_used": provider_used,
            "trace_steps": steps,
        }

    def _save_versioned_draft(self, state: PetitionAssistantState) -> Dict[str, Any]:
        db = self.session_factory()
        steps = list(state.get("trace_steps", []))
        try:
            prior_count = db.query(AIAnalysisReport).filter(AIAnalysisReport.report_type == "petition_memorandum").count()
            ver = state.get("version") or (prior_count + 1)
            rep = AIAnalysisReport(
                report_type="petition_memorandum",
                title=f"{sanitize_plain_text(state.get('topic') or 'Memorandum')[:200]} (v{ver})",
                summary_en=state.get("draft_en", ""),
                summary_hi=state.get("draft_hi", ""),
                report_payload={
                    "version": ver,
                    "addressed_to": state.get("addressed_to", ""),
                    "short_summary": state.get("short_summary", ""),
                    "demands": state.get("demands", []),
                    "legal_refs": state.get("legal_refs", []),
                    "submission_status": state.get("submission_status", "draft"),
                    "provider_used": state.get("provider_used", "none"),
                },
                approval_status="pending_review",
                created_by_id=state.get("user_id"),
            )
            db.add(rep)
            db.flush()
            db.add(
                AIApproval(
                    target_type="petition_memorandum",
                    target_id=str(rep.id),
                    thread_id=state.get("thread_id", ""),
                    status="pending",
                )
            )
            db.commit()
            db.refresh(rep)
            steps.append(f"save_versioned_draft:id={rep.id}:v={ver}")
            return {"report_id": rep.id, "version": ver, "trace_steps": steps}
        finally:
            db.close()

    def _human_review(self, state: PetitionAssistantState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        payload = interrupt(
            {
                "action": "approve_memorandum",
                "report_id": state.get("report_id"),
                "version": state.get("version", 1),
            }
        )
        decision = "rejected"
        reviewer_id = None
        notes = ""
        if isinstance(payload, dict):
            decision = "approved" if payload.get("approve") else "rejected"
            reviewer_id = payload.get("reviewer_id")
            notes = str(payload.get("notes", ""))
        steps.append(f"human_review:{decision}")
        return {"approval_decision": decision, "reviewer_id": reviewer_id, "reviewer_notes": notes, "trace_steps": steps}

    def _publish_or_reject(self, state: PetitionAssistantState) -> Dict[str, Any]:
        decision = state.get("approval_decision", "rejected")
        report_id = state.get("report_id")
        steps = list(state.get("trace_steps", []))
        db = self.session_factory()
        try:
            if report_id:
                rep = db.query(AIAnalysisReport).filter(AIAnalysisReport.id == report_id).first()
                if rep:
                    rep.approval_status = "approved" if decision == "approved" else "rejected"
                    if decision == "approved":
                        db.add(
                            Memorandum(
                                title_en=rep.title[:255],
                                title_hi=rep.title[:255],
                                submitted_to=str(rep.report_payload.get("addressed_to", "State Authorities"))[:200],
                                submission_date=date.today(),
                                reference_number=f"RCJP-MEMO-{report_id}",
                                summary_en=(rep.summary_en or "")[:2000],
                                summary_hi=(rep.summary_hi or "")[:2000],
                                is_published=True,
                            )
                        )
                app = (
                    db.query(AIApproval)
                    .filter(AIApproval.target_type == "petition_memorandum", AIApproval.target_id == str(report_id))
                    .first()
                )
                if app:
                    app.status = "approved" if decision == "approved" else "rejected"
                    app.reviewer_id = state.get("reviewer_id")
                    app.reviewer_notes = sanitize_plain_text(state.get("reviewer_notes", ""))[:1000]
                    app.decided_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            db.close()
        steps.append(f"publish_or_reject:{decision}")
        return {"status": "completed" if decision == "approved" else "rejected", "trace_steps": steps}

    def start_draft(
        self,
        *,
        user_id: Optional[int],
        topic: str,
        addressed_to: str = "UPPSC & State Government",
        execution_id: str = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = thread_id or f"pet-{uuid.uuid4().hex[:14]}"
        cfg = {"configurable": {"thread_id": tid}}
        res = self.graph.invoke(
            {
                "execution_id": execution_id,
                "thread_id": tid,
                "user_id": user_id,
                "topic": sanitize_plain_text(topic)[:200],
                "addressed_to": sanitize_plain_text(addressed_to)[:160],
                "submission_status": "draft",
                "trace_steps": [],
            },
            config=cfg,
        )
        snap = self.graph.get_state(cfg)
        interrupted = bool(snap.next)
        return {
            "thread_id": tid,
            "report_id": res.get("report_id"),
            "version": res.get("version", 1),
            "status": "awaiting_approval" if interrupted else res.get("status", "rejected"),
            "short_summary": res.get("short_summary", ""),
            "draft_en": res.get("draft_en", ""),
            "draft_hi": res.get("draft_hi", ""),
            "demands_count": len(res.get("demands", [])),
            "legal_refs": res.get("legal_refs", []),
            "provider_used": res.get("provider_used", "none"),
            "trace_steps": res.get("trace_steps", []),
        }

    def resume_review(self, *, thread_id: str, approve: bool, reviewer_id: int, notes: str = "") -> Dict[str, Any]:
        cfg = {"configurable": {"thread_id": thread_id}}
        res = self.graph.invoke(
            Command(resume={"approve": approve, "reviewer_id": reviewer_id, "notes": notes}),
            config=cfg,
        )
        return {
            "thread_id": thread_id,
            "report_id": res.get("report_id"),
            "status": res.get("status", "completed" if approve else "rejected"),
            "trace_steps": res.get("trace_steps", []),
        }
