from __future__ import annotations

import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from app.ai.checkpointer import SQLAlchemyCheckpointSaver
from app.ai.guardrails import detect_language_code, detect_prompt_injection, neutralize_untrusted_text, sanitize_ai_input
from app.ai.providers import ModelProviderService, ProviderError, ProviderNotConfiguredError
from app.ai.rag.ingestion import extract_text_from_pdf_bytes
from app.ai.rag.retrieval import retrieve_verified_chunks
from app.core.database import SessionLocal
from app.core.security import sanitize_plain_text
from app.models.ai import AIApproval, AIGrievanceDraft


class GrievanceAssistantState(TypedDict, total=False):
    execution_id: str
    thread_id: str
    user_id: Optional[int]
    raw_input: str
    sanitized_input: str
    rejection_reason: str
    language: str
    agency: str
    exam_name: str
    recruitment_year: Optional[int]
    stage: str
    issue_type: str
    attachment_bytes: bytes
    attachment_text: str
    relevant_rules: List[Dict[str, Any]]
    missing_information: List[str]
    recommended_documents: List[str]
    structured_draft: Dict[str, Any]
    completeness_score: int
    draft_id: Optional[int]
    approval_decision: str
    reviewer_id: Optional[int]
    reviewer_notes: str
    status: str
    provider_used: str
    trace_steps: List[str]


class GrievanceAssistantGraph:
    """
    Phase 5: 10-node Candidate Grievance Assistant with strict user privacy isolation
    and LangGraph HITL human_review before finalization.
    Never guarantees legal entitlement or profiles candidates politically.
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
        b = StateGraph(GrievanceAssistantState)
        b.add_node("receive_grievance", self._receive_grievance)
        b.add_node("extract_issue", self._extract_issue)
        b.add_node("classify_recruitment", self._classify_recruitment)
        b.add_node("extract_document_information", self._extract_document_information)
        b.add_node("retrieve_relevant_rules", self._retrieve_relevant_rules)
        b.add_node("identify_missing_information", self._identify_missing_information)
        b.add_node("generate_grievance_draft", self._generate_grievance_draft)
        b.add_node("check_completeness", self._check_completeness)
        b.add_node("human_review", self._human_review)
        b.add_node("finalize_grievance", self._finalize_grievance)

        b.add_edge(START, "receive_grievance")
        b.add_conditional_edges(
            "receive_grievance",
            lambda s: "reject" if s.get("rejection_reason") else "ok",
            {"reject": END, "ok": "extract_issue"},
        )
        b.add_edge("extract_issue", "classify_recruitment")
        b.add_edge("classify_recruitment", "extract_document_information")
        b.add_edge("extract_document_information", "retrieve_relevant_rules")
        b.add_edge("retrieve_relevant_rules", "identify_missing_information")
        b.add_edge("identify_missing_information", "generate_grievance_draft")
        b.add_edge("generate_grievance_draft", "check_completeness")
        b.add_edge("check_completeness", "human_review")
        b.add_edge("human_review", "finalize_grievance")
        b.add_edge("finalize_grievance", END)
        return b.compile(checkpointer=self.checkpointer)

    def _receive_grievance(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        raw = state.get("raw_input", "")
        cleaned = sanitize_ai_input(raw)
        flagged, _pat = detect_prompt_injection(raw)
        steps = list(state.get("trace_steps", []))
        steps.append("receive_grievance")
        if not cleaned:
            return {"rejection_reason": "Grievance description cannot be empty.", "status": "rejected", "trace_steps": steps}
        if flagged:
            return {
                "rejection_reason": "Blocked by security guardrails.",
                "status": "rejected",
                "trace_steps": steps,
            }
        return {"sanitized_input": cleaned, "language": detect_language_code(cleaned), "trace_steps": steps}

    def _extract_issue(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        q = state.get("sanitized_input", "").lower()
        if any(k in q for k in ("cutoff", "merit", "marks", "migration", "कटऑफ", "मेरिट")):
            issue = "merit_or_cutoff_calculation"
        elif any(k in q for k in ("horizontal", "women", "ph", "pwd", "ex-servicemen")):
            issue = "horizontal_reservation_adjustment"
        elif any(k in q for k in ("certificate", "ews", "obc", "validity")):
            issue = "category_certificate_verification"
        else:
            issue = "general_recruitment_clarification"
        steps = list(state.get("trace_steps", []))
        steps.append(f"extract_issue:{issue}")
        return {"issue_type": issue, "trace_steps": steps}

    def _classify_recruitment(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        text = state.get("sanitized_input", "")
        upper = text.upper()
        lower = text.lower()
        agency = "UPPSC" if "UPPSC" in upper or "PCS" in upper or "RO/ARO" in upper else (
            "UPSSSC" if "UPSSSC" in upper else (
                "UPESSC" if "UPESSC" in upper else ("UPPRPB" if "UPPRPB" in upper else "Unspecified")
            )
        )
        exam_name = "UPPSC PCS" if "PCS" in upper else ("UPPSC RO/ARO" if "RO/ARO" in upper else f"{agency} Recruitment")
        year_m = re.search(r"\b(20\d{2})\b", text)
        year = int(year_m.group(1)) if year_m else None
        stage = (
            "Preliminary" if ("prelim" in lower or "प्रारंभिक" in lower) else
            "Mains" if ("main" in lower or "मुख्य" in lower) else
            "Interview" if ("interview" in lower or "साक्षात्कार" in lower) else
            "Final" if ("final" in lower or "अंतिम" in lower) else "Unspecified"
        )
        steps = list(state.get("trace_steps", []))
        steps.append(f"classify_recruitment:{agency}:{stage}")
        return {"agency": agency, "exam_name": exam_name, "recruitment_year": year, "stage": stage, "trace_steps": steps}

    def _extract_document_information(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        raw_bytes = state.get("attachment_bytes") or b""
        extracted = ""
        if raw_bytes and raw_bytes.startswith(b"%PDF-"):
            pages, _cnt, _scan, _ocr, _note = extract_text_from_pdf_bytes(raw_bytes)
            extracted = "\n".join(txt for _p, txt in pages)[:2500]
        elif raw_bytes:
            extracted = neutralize_untrusted_text(raw_bytes.decode("utf-8", errors="ignore"))[:2500]
        steps = list(state.get("trace_steps", []))
        steps.append(f"extract_document_information:chars={len(extracted)}")
        return {"attachment_text": extracted, "trace_steps": steps}

    def _retrieve_relevant_rules(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        db = self.session_factory()
        try:
            q = f"{state.get('agency', '')} {state.get('stage', '')} {state.get('sanitized_input', '')}"
            rules = retrieve_verified_chunks(
                db,
                query=q,
                execution_id=state.get("execution_id", ""),
                top_k=4,
                provider_service=self.provider_service,
            )
        finally:
            db.close()
        steps = list(state.get("trace_steps", []))
        steps.append(f"retrieve_relevant_rules:{len(rules)}")
        return {"relevant_rules": rules, "trace_steps": steps}

    def _identify_missing_information(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        text = (state.get("sanitized_input", "") + " " + state.get("attachment_text", "")).lower()
        missing: List[str] = []
        docs_needed = [
            "Official recruitment advertisement / notification",
            "Published stage-wise category cutoff notice",
            "Candidate result / marksheet / scorecard (redacted IDs if sharing for review)",
        ]
        if state.get("agency") == "Unspecified":
            missing.append("Recruitment agency name (e.g., UPPSC, UPSSSC, UPESSC, UPPRPB)")
        if not state.get("recruitment_year"):
            missing.append("Recruitment / advertisement year (e.g., 2023, 2024)")
        if state.get("stage") == "Unspecified":
            missing.append("Recruitment stage (Preliminary, Mains, Interview, or Final)")
        if "advertisement" not in text and "advt" not in text and "विज्ञापन" not in text:
            missing.append("Advertisement number")
        if "cutoff" not in text and "marks" not in text and "कटऑफ" not in text and "अंक" not in text:
            missing.append("Candidate marks and relevant published open/category cutoff figures")

        steps = list(state.get("trace_steps", []))
        steps.append(f"identify_missing_information:{len(missing)}")
        return {"missing_information": missing, "recommended_documents": docs_needed, "trace_steps": steps}

    def _generate_grievance_draft(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        lang = state.get("language", "en")
        agency = state.get("agency", "UPPSC")
        exam = state.get("exam_name", "Recruitment Examination")
        stage = state.get("stage", "Unspecified")
        rules = state.get("relevant_rules", [])
        cited_titles = [r["title"] for r in rules]

        disclaimer = (
            "Clarification & Legal Notice: This draft seeks factual clarification and record verification from the authority. "
            "It does not guarantee legal entitlement or adjudicate disputed judicial matters."
            if lang == "en"
            else "स्पष्टीकरण एवं कानूनी सूचना: यह मसौदा प्राधिकरण से तथ्यात्मक स्पष्टीकरण और अभिलेख सत्यापन का अनुरोध करता है। "
            "यह किसी कानूनी अधिकार की गारंटी नहीं देता।"
        )

        body_text = (
            f"Subject: Request for Clarification Regarding Merit/Cutoff & Reservation Application — {exam} ({stage})\n\n"
            f"Concern Summary: {state.get('sanitized_input', '')}\n\n"
            f"Relevant Verified References: {', '.join(cited_titles) if cited_titles else 'Applicable recruitment rules and reservation provisions (verify against official advertisement)'}.\n\n"
            f"Relief Requested: Kindly provide category-wise cutoff details and clarify how open merit consideration was applied at the {stage} stage.\n\n"
            f"{disclaimer}"
        )
        provider_used = "template_structured"

        try:
            res = self.provider_service.invoke_chat(
                [
                    SystemMessage(
                        content=(
                            "Organize a polite, factual representation/clarification draft in the user's language "
                            "(Hindi or English) based strictly on their concern and retrieved verified rules. "
                            "NEVER guarantee that the candidate's claim is legally valid."
                        )
                    ),
                    HumanMessage(
                        content=(
                            f"Language: {lang}\nAgency: {agency} | Exam: {exam} | Stage: {stage}\n"
                            f"Concern: {state.get('sanitized_input', '')}\n"
                            f"Verified Citations: {cited_titles}"
                        )
                    ),
                ],
                tier="chat",
            )
            body_text = f"{res.content}\n\n{disclaimer}"
            provider_used = res.provider
        except (ProviderNotConfiguredError, ProviderError):
            pass

        draft = {
            "recruitment": exam,
            "agency": agency,
            "year": state.get("recruitment_year"),
            "stage": stage,
            "concern": state.get("issue_type"),
            "documents_required": state.get("recommended_documents", []),
            "relevant_rules": [{"title": r["title"], "url": r.get("official_url", "")} for r in rules],
            "suggested_grievance_draft": body_text,
            "disclaimer": disclaimer,
        }
        steps = list(state.get("trace_steps", []))
        steps.append(f"generate_grievance_draft:{provider_used}")
        return {"structured_draft": draft, "provider_used": provider_used, "trace_steps": steps}

    def _check_completeness(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        missing = state.get("missing_information", [])
        score = max(20, 100 - len(missing) * 16)
        db = self.session_factory()
        steps = list(state.get("trace_steps", []))
        try:
            rec = AIGrievanceDraft(
                user_id=state.get("user_id"),
                language=state.get("language", "en"),
                raw_input=state.get("sanitized_input", ""),
                structured_draft=state.get("structured_draft", {}),
                missing_info=missing,
                status="pending_review",
            )
            db.add(rec)
            db.flush()
            db.add(
                AIApproval(
                    target_type="grievance_draft",
                    target_id=str(rec.id),
                    thread_id=state.get("thread_id", ""),
                    status="pending",
                )
            )
            db.commit()
            db.refresh(rec)
            steps.append(f"check_completeness:score={score}:draft_id={rec.id}")
            return {"completeness_score": score, "draft_id": rec.id, "trace_steps": steps}
        finally:
            db.close()

    def _human_review(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        payload = interrupt(
            {
                "action": "review_grievance_draft",
                "draft_id": state.get("draft_id"),
                "completeness_score": state.get("completeness_score"),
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

    def _finalize_grievance(self, state: GrievanceAssistantState) -> Dict[str, Any]:
        decision = state.get("approval_decision", "rejected")
        draft_id = state.get("draft_id")
        steps = list(state.get("trace_steps", []))
        db = self.session_factory()
        try:
            if draft_id:
                draft = db.query(AIGrievanceDraft).filter(AIGrievanceDraft.id == draft_id).first()
                if draft:
                    draft.status = "finalized" if decision == "approved" else "rejected"
                approval = (
                    db.query(AIApproval)
                    .filter(AIApproval.target_type == "grievance_draft", AIApproval.target_id == str(draft_id))
                    .first()
                )
                if approval:
                    approval.status = "approved" if decision == "approved" else "rejected"
                    approval.reviewer_id = state.get("reviewer_id")
                    approval.reviewer_notes = sanitize_plain_text(state.get("reviewer_notes", ""))[:1000]
                    approval.decided_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            db.close()
        steps.append(f"finalize_grievance:{decision}")
        return {"status": "completed" if decision == "approved" else "rejected", "trace_steps": steps}

    def start_draft(
        self,
        *,
        user_id: Optional[int],
        raw_input: str,
        attachment_bytes: bytes = b"",
        execution_id: str = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = thread_id or f"grv-{uuid.uuid4().hex[:14]}"
        cfg = {"configurable": {"thread_id": tid}}
        res = self.graph.invoke(
            {
                "execution_id": execution_id,
                "thread_id": tid,
                "user_id": user_id,
                "raw_input": raw_input,
                "attachment_bytes": attachment_bytes,
                "trace_steps": [],
            },
            config=cfg,
        )
        snap = self.graph.get_state(cfg)
        interrupted = bool(snap.next)
        return {
            "thread_id": tid,
            "draft_id": res.get("draft_id"),
            "status": "awaiting_approval" if interrupted else res.get("status", "rejected"),
            "rejection_reason": res.get("rejection_reason", ""),
            "language": res.get("language", "en"),
            "completeness_score": res.get("completeness_score", 0),
            "missing_information": res.get("missing_information", []),
            "structured_draft": res.get("structured_draft", {}),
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
            "draft_id": res.get("draft_id"),
            "status": res.get("status", "completed" if approve else "rejected"),
            "trace_steps": res.get("trace_steps", []),
        }
