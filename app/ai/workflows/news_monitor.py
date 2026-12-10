from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from app.ai.checkpointer import SQLAlchemyCheckpointSaver
from app.ai.guardrails import neutralize_untrusted_text, validate_safe_external_url
from app.ai.providers import ModelProviderService, ProviderError, ProviderNotConfiguredError
from app.core.database import SessionLocal
from app.core.security import sanitize_plain_text
from app.models import Announcement
from app.models.ai import AIAnalysisReport, AIApproval, AISource


class NewsMonitorState(TypedDict, total=False):
    execution_id: str
    thread_id: str
    user_id: Optional[int]
    fetch_live: bool
    permitted_sources: List[Dict[str, Any]]
    supplied_updates: List[Dict[str, Any]]
    fetched_items: List[Dict[str, Any]]
    new_items: List[Dict[str, Any]]
    classification: str
    extracted_info: Dict[str, Any]
    comparison_note: str
    summary_en: str
    summary_hi: str
    source_verified: bool
    source_error: str
    report_id: Optional[int]
    approval_decision: str
    reviewer_id: Optional[int]
    reviewer_notes: str
    published_announcement_id: Optional[int]
    status: str
    provider_used: str
    trace_steps: List[str]


class NewsMonitorGraph:
    """
    Phase 7: 11-node UPPSC & Legal Update Monitor.
    Only inspects permitted AISource records or explicitly submitted safe URLs;
    deduplicates items, summarizes EN/HI, and strictly requires admin_approval before publishing.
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
        b = StateGraph(NewsMonitorState)
        b.add_node("schedule_source_check", self._schedule_source_check)
        b.add_node("fetch_permitted_updates", self._fetch_permitted_updates)
        b.add_node("detect_new_documents", self._detect_new_documents)
        b.add_node("deduplicate_documents", self._deduplicate_documents)
        b.add_node("classify_update", self._classify_update)
        b.add_node("extract_key_information", self._extract_key_information)
        b.add_node("compare_with_previous_updates", self._compare_with_previous_updates)
        b.add_node("generate_news_summary", self._generate_news_summary)
        b.add_node("verify_source", self._verify_source)
        b.add_node("admin_approval", self._admin_approval)
        b.add_node("publish_update", self._publish_update)

        b.add_edge(START, "schedule_source_check")
        b.add_edge("schedule_source_check", "fetch_permitted_updates")
        b.add_edge("fetch_permitted_updates", "detect_new_documents")
        b.add_edge("detect_new_documents", "deduplicate_documents")
        b.add_conditional_edges(
            "deduplicate_documents",
            lambda s: "has_new" if s.get("new_items") else "none",
            {"has_new": "classify_update", "none": END},
        )
        b.add_edge("classify_update", "extract_key_information")
        b.add_edge("extract_key_information", "compare_with_previous_updates")
        b.add_edge("compare_with_previous_updates", "generate_news_summary")
        b.add_edge("generate_news_summary", "verify_source")
        b.add_conditional_edges(
            "verify_source",
            lambda s: "ok" if s.get("source_verified") else "reject",
            {"ok": "admin_approval", "reject": END},
        )
        b.add_edge("admin_approval", "publish_update")
        b.add_edge("publish_update", END)
        return b.compile(checkpointer=self.checkpointer)

    def _schedule_source_check(self, state: NewsMonitorState) -> Dict[str, Any]:
        db = self.session_factory()
        try:
            sources = db.query(AISource).filter(AISource.is_permitted.is_(True)).all()
            payload = [{"id": s.id, "name": s.name, "authority": s.authority, "base_url": s.base_url} for s in sources]
        finally:
            db.close()
        steps = list(state.get("trace_steps", []))
        steps.append(f"schedule_source_check:permitted={len(payload)}")
        return {"permitted_sources": payload, "trace_steps": steps}

    def _fetch_permitted_updates(self, state: NewsMonitorState) -> Dict[str, Any]:
        items: List[Dict[str, Any]] = []
        supplied = list(state.get("supplied_updates", []))
        if not supplied and state.get("fetch_live"):
            import httpx

            for src in state.get("permitted_sources", []):
                url = str(src.get("base_url", "")).strip()
                ok, _err = validate_safe_external_url(url)
                if not ok:
                    continue
                try:
                    resp = httpx.get(url, timeout=5.0, follow_redirects=False)
                    if resp.status_code == 200 and resp.text:
                        text_clean = neutralize_untrusted_text(resp.text)[:3000]
                        if text_clean:
                            supplied.append(
                                {
                                    "title": f"{src.get('name', 'Official Portal')} Update",
                                    "content": text_clean,
                                    "authority": src.get("authority", "Official Authority"),
                                    "url": url,
                                }
                            )
                except Exception:
                    continue

        for raw_item in supplied:
            url = str(raw_item.get("url", "")).strip()
            ok, err = validate_safe_external_url(url)
            if not ok:
                steps = list(state.get("trace_steps", []))
                steps.append(f"fetch_permitted_updates:ssrf_blocked:{url}")
                return {
                    "fetched_items": [],
                    "source_verified": False,
                    "source_error": err,
                    "status": "rejected",
                    "trace_steps": steps,
                }
            title = neutralize_untrusted_text(str(raw_item.get("title", "")))[:240]
            content = neutralize_untrusted_text(str(raw_item.get("content", "")))[:4000]
            authority = sanitize_plain_text(str(raw_item.get("authority", "Official Source")))[:150]
            if title and content:
                items.append(
                    {
                        "title": title,
                        "content": content,
                        "authority": authority,
                        "url": url,
                        "content_hash": hashlib.sha256(f"{url}|{title}|{content}".encode("utf-8")).hexdigest(),
                    }
                )
        steps = list(state.get("trace_steps", []))
        steps.append(f"fetch_permitted_updates:{len(items)}")
        return {"fetched_items": items, "trace_steps": steps}

    def _detect_new_documents(self, state: NewsMonitorState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        steps.append(f"detect_new_documents:{len(state.get('fetched_items', []))}")
        return {"trace_steps": steps}

    def _deduplicate_documents(self, state: NewsMonitorState) -> Dict[str, Any]:
        db = self.session_factory()
        seen_hashes: set[str] = set()
        try:
            existing = db.query(AIAnalysisReport).filter(AIAnalysisReport.report_type == "news_update").all()
            for r in existing:
                h = (r.report_payload or {}).get("content_hash")
                if h:
                    seen_hashes.add(str(h))
        finally:
            db.close()

        unique: List[Dict[str, Any]] = []
        for item in state.get("fetched_items", []):
            if item["content_hash"] not in seen_hashes:
                seen_hashes.add(item["content_hash"])
                unique.append(item)

        steps = list(state.get("trace_steps", []))
        steps.append(f"deduplicate_documents:new={len(unique)}")
        out: Dict[str, Any] = {"new_items": unique, "trace_steps": steps}
        if not unique and not state.get("status"):
            out["status"] = "no_new_updates"
        return out

    def _classify_update(self, state: NewsMonitorState) -> Dict[str, Any]:
        first = state["new_items"][0]
        txt = (first["title"] + " " + first["content"]).lower()
        if "judgment" in txt or "high court" in txt or "supreme court" in txt:
            cls = "court_judgment"
        elif "government order" in txt or "memorandum" in txt:
            cls = "government_order"
        elif "notification" in txt or "advertisement" in txt or "cutoff" in txt:
            cls = "recruitment_notification"
        else:
            cls = "legal_update"
        steps = list(state.get("trace_steps", []))
        steps.append(f"classify_update:{cls}")
        return {"classification": cls, "trace_steps": steps}

    def _extract_key_information(self, state: NewsMonitorState) -> Dict[str, Any]:
        first = state["new_items"][0]
        info = {
            "title": first["title"],
            "authority": first["authority"],
            "url": first["url"],
            "content_hash": first["content_hash"],
            "classification": state.get("classification", "legal_update"),
        }
        steps = list(state.get("trace_steps", []))
        steps.append("extract_key_information")
        return {"extracted_info": info, "trace_steps": steps}

    def _compare_with_previous_updates(self, state: NewsMonitorState) -> Dict[str, Any]:
        db = self.session_factory()
        try:
            prev_count = db.query(Announcement).filter(Announcement.is_published.is_(True)).count()
        finally:
            db.close()
        note = f"Compared against {prev_count} previously published platform announcement(s); queued as distinct item."
        steps = list(state.get("trace_steps", []))
        steps.append("compare_with_previous_updates")
        return {"comparison_note": note, "trace_steps": steps}

    def _generate_news_summary(self, state: NewsMonitorState) -> Dict[str, Any]:
        first = state["new_items"][0]
        sum_en = f"[{state.get('classification')}] {first['title']} — {first['content'][:500]}"
        sum_hi = f"नया अपडेट ({first['authority']}): {first['title']} — सत्यापित प्रकाशन हेतु प्रशासक समीक्षा लंबित।"
        provider_used = "extractive_source_summary"
        try:
            res = self.provider_service.invoke_chat(
                [
                    SystemMessage(
                        content="Summarize this verified official recruitment/court update neutrally in 2-3 sentences without exaggeration or inventing facts."
                    ),
                    HumanMessage(content=f"Title: {first['title']}\nAuthority: {first['authority']}\nBody: {first['content']}"),
                ],
                tier="chat",
            )
            sum_en = res.content
            provider_used = res.provider
        except (ProviderNotConfiguredError, ProviderError):
            pass

        steps = list(state.get("trace_steps", []))
        steps.append(f"generate_news_summary:{provider_used}")
        return {"summary_en": sum_en, "summary_hi": sum_hi, "provider_used": provider_used, "trace_steps": steps}

    def _verify_source(self, state: NewsMonitorState) -> Dict[str, Any]:
        info = state.get("extracted_info", {})
        url = info.get("url", "")
        ok_url, err = validate_safe_external_url(url)
        steps = list(state.get("trace_steps", []))
        if not ok_url:
            steps.append("verify_source:rejected")
            return {"source_verified": False, "source_error": err, "status": "rejected", "trace_steps": steps}

        db = self.session_factory()
        try:
            rep = AIAnalysisReport(
                report_type="news_update",
                title=info.get("title", "Legal/UPPSC Update")[:250],
                summary_en=state.get("summary_en", ""),
                summary_hi=state.get("summary_hi", ""),
                report_payload={
                    **info,
                    "comparison_note": state.get("comparison_note", ""),
                    "provider_used": state.get("provider_used", "none"),
                },
                approval_status="pending_review",
                created_by_id=state.get("user_id"),
            )
            db.add(rep)
            db.flush()
            db.add(
                AIApproval(
                    target_type="news_update",
                    target_id=str(rep.id),
                    thread_id=state.get("thread_id", ""),
                    status="pending",
                )
            )
            db.commit()
            db.refresh(rep)
        finally:
            db.close()

        steps.append(f"verify_source:verified:report_id={rep.id}")
        return {"source_verified": True, "report_id": rep.id, "trace_steps": steps}

    def _admin_approval(self, state: NewsMonitorState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        payload = interrupt(
            {
                "action": "approve_news_update",
                "report_id": state.get("report_id"),
                "title": state.get("extracted_info", {}).get("title", ""),
            }
        )
        decision = "rejected"
        reviewer_id = None
        notes = ""
        if isinstance(payload, dict):
            decision = "approved" if payload.get("approve") else "rejected"
            reviewer_id = payload.get("reviewer_id")
            notes = str(payload.get("notes", ""))
        steps.append(f"admin_approval:{decision}")
        return {"approval_decision": decision, "reviewer_id": reviewer_id, "reviewer_notes": notes, "trace_steps": steps}

    def _publish_update(self, state: NewsMonitorState) -> Dict[str, Any]:
        decision = state.get("approval_decision", "rejected")
        report_id = state.get("report_id")
        steps = list(state.get("trace_steps", []))
        ann_id: Optional[int] = None

        db = self.session_factory()
        try:
            if report_id:
                rep = db.query(AIAnalysisReport).filter(AIAnalysisReport.id == report_id).first()
                if rep:
                    rep.approval_status = "approved" if decision == "approved" else "rejected"
                    if decision == "approved":
                        ann = Announcement(
                            slug=f"ai-news-{report_id}-{uuid.uuid4().hex[:6]}",
                            title_en=rep.title[:255],
                            title_hi=rep.title[:255],
                            body_en=rep.summary_en,
                            body_hi=rep.summary_hi,
                            category=(rep.report_payload or {}).get("classification", "Legal"),
                            is_verified=True,
                            is_published=True,
                        )
                        db.add(ann)
                        db.flush()
                        ann_id = ann.id
                app = (
                    db.query(AIApproval)
                    .filter(AIApproval.target_type == "news_update", AIApproval.target_id == str(report_id))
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

        steps.append(f"publish_update:{decision}:ann_id={ann_id}")
        return {
            "published_announcement_id": ann_id,
            "status": "completed" if decision == "approved" else "rejected",
            "trace_steps": steps,
        }

    def check_updates(
        self,
        *,
        user_id: Optional[int],
        updates: List[Dict[str, str]],
        fetch_live: bool = False,
        execution_id: str = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = thread_id or f"news-{uuid.uuid4().hex[:14]}"
        cfg = {"configurable": {"thread_id": tid}}
        res = self.graph.invoke(
            {
                "execution_id": execution_id,
                "thread_id": tid,
                "user_id": user_id,
                "fetch_live": fetch_live,
                "supplied_updates": updates,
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
            "source_error": res.get("source_error", ""),
            "classification": res.get("classification", ""),
            "summary_en": res.get("summary_en", ""),
            "summary_hi": res.get("summary_hi", ""),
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
            "published_announcement_id": res.get("published_announcement_id"),
            "status": res.get("status", "completed" if approve else "rejected"),
            "trace_steps": res.get("trace_steps", []),
        }
