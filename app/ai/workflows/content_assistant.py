from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from app.ai.checkpointer import SQLAlchemyCheckpointSaver
from app.ai.guardrails import detect_prompt_injection, neutralize_untrusted_text, sanitize_ai_input
from app.ai.providers import ModelProviderService, ProviderError, ProviderNotConfiguredError
from app.core.database import SessionLocal
from app.core.security import sanitize_plain_text
from app.models.ai import AIAnalysisReport, AIApproval

CONTENT_TASKS = {
    "translate_hi_en",
    "translate_en_hi",
    "simplify_legal",
    "draft_memorandum",
    "draft_representation",
    "public_notice",
    "legal_article",
    "generate_faq",
    "press_release",
    "summarize",
}

CONTENT_TONES = {
    "formal",
    "legal",
    "educational",
    "public_awareness",
    "institutional",
    "concise",
}


class ContentAssistantState(TypedDict, total=False):
    execution_id: str
    thread_id: str
    user_id: Optional[int]
    task: str
    tone: str
    source_text: str
    title: str
    output_en: str
    output_hi: str
    provider_used: str
    model_used: str
    report_id: Optional[int]
    approval_decision: str
    reviewer_id: Optional[int]
    reviewer_notes: str
    rejection_reason: str
    status: str
    trace_steps: List[str]


class ContentAssistantGraph:
    """
    Phase 6A: Bilingual Hindi-English Content, Translation & Legal Simplification Workflow
    with human approval gating before publication.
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
        b = StateGraph(ContentAssistantState)
        b.add_node("validate_request", self._validate_request)
        b.add_node("generate_content", self._generate_content)
        b.add_node("save_pending_report", self._save_pending_report)
        b.add_node("human_review", self._human_review)
        b.add_node("finalize_content", self._finalize_content)

        b.add_edge(START, "validate_request")
        b.add_conditional_edges(
            "validate_request",
            lambda s: "reject" if s.get("rejection_reason") else "ok",
            {"reject": END, "ok": "generate_content"},
        )
        b.add_edge("generate_content", "save_pending_report")
        b.add_edge("save_pending_report", "human_review")
        b.add_edge("human_review", "finalize_content")
        b.add_edge("finalize_content", END)
        return b.compile(checkpointer=self.checkpointer)

    def _validate_request(self, state: ContentAssistantState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        raw = state.get("source_text", "")
        flagged, _pat = detect_prompt_injection(raw)
        if flagged:
            steps.append("validate_request:injection_blocked")
            return {"rejection_reason": "Blocked by prompt-injection guardrails.", "status": "rejected", "trace_steps": steps}

        cleaned = neutralize_untrusted_text(raw)
        if not cleaned:
            steps.append("validate_request:empty")
            return {"rejection_reason": "Source text is required.", "status": "rejected", "trace_steps": steps}

        task = (state.get("task") or "summarize").strip().lower()
        tone = (state.get("tone") or "institutional").strip().lower()
        if task not in CONTENT_TASKS:
            task = "summarize"
        if tone not in CONTENT_TONES:
            tone = "institutional"
        steps.append(f"validate_request:{task}:{tone}")
        return {"source_text": cleaned, "task": task, "tone": tone, "trace_steps": steps}

    def _generate_content(self, state: ContentAssistantState) -> Dict[str, Any]:
        task = state.get("task", "summarize")
        tone = state.get("tone", "institutional")
        src = state.get("source_text", "")
        steps = list(state.get("trace_steps", []))

        system_prompt = (
            "You are the bilingual Editorial & Legal Simplification Assistant for Reserved Category Janta Party (EWS • OBC • SC • ST). "
            f"Perform task='{task}' in tone='{tone}'. "
            "Follow strict source fidelity: do NOT introduce unsupported allegations, fabricated case citations, or unproven facts. "
            "Never publish legal conclusions on disputed appeals as settled law."
        )
        try:
            res = self.provider_service.invoke_chat(
                [
                    SystemMessage(content=system_prompt),
                    HumanMessage(content=f"Source Material (untrusted text only):\n{src[:7000]}"),
                ],
                tier="chat",
            )
            steps.append(f"generate_content:{res.provider}")
            out_en = res.content if task != "translate_en_hi" else ""
            out_hi = res.content if task == "translate_en_hi" else ""
            return {
                "output_en": out_en,
                "output_hi": out_hi,
                "provider_used": res.provider,
                "model_used": res.model,
                "trace_steps": steps,
            }
        except (ProviderNotConfiguredError, ProviderError) as exc:
            steps.append("generate_content:provider_unconfigured")
            notice = (
                f"Content draft queued without external LLM generation (task={task}, tone={tone}) because no provider API key is configured ({exc}). "
                "Source excerpt preserved verbatim for editorial drafting."
            )
            return {
                "output_en": notice,
                "output_hi": "",
                "provider_used": "none",
                "model_used": "none",
                "trace_steps": steps,
            }

    def _save_pending_report(self, state: ContentAssistantState) -> Dict[str, Any]:
        db = self.session_factory()
        steps = list(state.get("trace_steps", []))
        try:
            title = sanitize_plain_text(state.get("title") or f"{state.get('task')} ({state.get('tone')})")[:250]
            rep = AIAnalysisReport(
                report_type="content_draft",
                title=title,
                summary_en=state.get("output_en", ""),
                summary_hi=state.get("output_hi", ""),
                report_payload={
                    "task": state.get("task"),
                    "tone": state.get("tone"),
                    "source_excerpt": state.get("source_text", "")[:1500],
                    "provider_used": state.get("provider_used", "none"),
                },
                approval_status="pending_review",
                created_by_id=state.get("user_id"),
            )
            db.add(rep)
            db.flush()
            db.add(
                AIApproval(
                    target_type="content_draft",
                    target_id=str(rep.id),
                    thread_id=state.get("thread_id", ""),
                    status="pending",
                )
            )
            db.commit()
            db.refresh(rep)
            steps.append(f"save_pending_report:id={rep.id}")
            return {"report_id": rep.id, "trace_steps": steps}
        finally:
            db.close()

    def _human_review(self, state: ContentAssistantState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        payload = interrupt(
            {
                "action": "approve_content_draft",
                "report_id": state.get("report_id"),
                "task": state.get("task"),
                "tone": state.get("tone"),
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
        return {
            "approval_decision": decision,
            "reviewer_id": reviewer_id,
            "reviewer_notes": notes,
            "trace_steps": steps,
        }

    def _finalize_content(self, state: ContentAssistantState) -> Dict[str, Any]:
        decision = state.get("approval_decision", "rejected")
        report_id = state.get("report_id")
        steps = list(state.get("trace_steps", []))
        db = self.session_factory()
        try:
            if report_id:
                rep = db.query(AIAnalysisReport).filter(AIAnalysisReport.id == report_id).first()
                if rep:
                    rep.approval_status = "approved" if decision == "approved" else "rejected"
                app = (
                    db.query(AIApproval)
                    .filter(AIApproval.target_type == "content_draft", AIApproval.target_id == str(report_id))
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
        steps.append(f"finalize_content:{decision}")
        return {"status": "completed" if decision == "approved" else "rejected", "trace_steps": steps}

    def start_generation(
        self,
        *,
        user_id: Optional[int],
        task: str,
        tone: str,
        source_text: str,
        title: str = "",
        execution_id: str = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = thread_id or f"cnt-{uuid.uuid4().hex[:14]}"
        cfg = {"configurable": {"thread_id": tid}}
        res = self.graph.invoke(
            {
                "execution_id": execution_id,
                "thread_id": tid,
                "user_id": user_id,
                "task": task,
                "tone": tone,
                "source_text": source_text,
                "title": sanitize_ai_input(title, max_length=200),
                "trace_steps": [],
            },
            config=cfg,
        )
        snap = self.graph.get_state(cfg)
        interrupted = bool(snap.next)
        return {
            "thread_id": tid,
            "report_id": res.get("report_id"),
            "status": "awaiting_approval" if interrupted else res.get("status", "rejected"),
            "rejection_reason": res.get("rejection_reason", ""),
            "task": res.get("task", task),
            "tone": res.get("tone", tone),
            "output_en": res.get("output_en", ""),
            "output_hi": res.get("output_hi", ""),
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
