from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, TypedDict

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from app.ai.checkpointer import SQLAlchemyCheckpointSaver
from app.ai.guardrails import neutralize_untrusted_text
from app.ai.providers import ModelProviderService, ProviderError, ProviderNotConfiguredError
from app.ai.rag.ingestion import extract_text_from_pdf_bytes, try_ocr_image_bytes
from app.core.database import SessionLocal
from app.core.security import sanitize_plain_text
from app.models.ai import AIAnalysisReport, AIApproval, AIDocument, AIDocumentVersion

_PROVISION_PATTERNS = [
    r"Article\s+(?:14|15(?:\(\d+\))?|16(?:\(\d+[A-Z]?\))?|335)\b",
    r"Section\s+3(?:\(\d+\))?\b",
    r"(?:U\.?P\.?|Uttar Pradesh)\s+Public\s+Services\s+\(Reservation[^)]+\)\s+Act,\s+1994",
    r"Office\s+Memorandum\s+(?:dated\s+)?\d{1,2}\s+[A-Za-z]+\s+\d{4}",
    r"G\.?O\.?\s*(?:No\.?|संख्या)?\s*[\w\-/]+\d{4}",
]


class DocumentAnalyzerState(TypedDict, total=False):
    execution_id: str
    thread_id: str
    document_id: Optional[int]
    user_id: Optional[int]
    filename: str
    raw_bytes: bytes
    raw_text: str
    file_valid: bool
    validation_error: str
    extracted_text: str
    pages: List[tuple[int, str]]
    page_count: int
    is_scanned: bool
    used_ocr: bool
    ocr_note: str
    document_type: str
    legal_nature: str
    extracted_metadata: Dict[str, Any]
    legal_provisions: List[str]
    important_paragraphs: List[Dict[str, Any]]
    summary_en: str
    summary_hi: str
    observations: List[str]
    affected_recruitments: List[str]
    comparison_notes: List[str]
    report_id: Optional[int]
    provider_used: str
    model_used: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    approval_decision: str  # approved | rejected | pending_review
    reviewer_id: Optional[int]
    reviewer_notes: str
    status: str
    trace_steps: List[str]


class DocumentAnalyzerGraph:
    """
    Phase 3: 15-node LangGraph workflow for analyzing judgments, government orders,
    and recruitment notifications with LangGraph interrupt()-based human review.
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
        b = StateGraph(DocumentAnalyzerState)
        b.add_node("receive_document", self._receive_document)
        b.add_node("validate_file", self._validate_file)
        b.add_node("extract_document_text", self._extract_document_text)
        b.add_node("detect_scanned_document", self._detect_scanned_document)
        b.add_node("run_ocr_if_required", self._run_ocr_if_required)
        b.add_node("identify_document_type", self._identify_document_type)
        b.add_node("extract_metadata", self._extract_metadata)
        b.add_node("extract_legal_provisions", self._extract_legal_provisions)
        b.add_node("identify_important_paragraphs", self._identify_important_paragraphs)
        b.add_node("generate_summary", self._generate_summary)
        b.add_node("identify_affected_recruitments", self._identify_affected_recruitments)
        b.add_node("compare_with_existing_documents", self._compare_with_existing_documents)
        b.add_node("generate_analysis_report", self._generate_analysis_report)
        b.add_node("human_review", self._human_review)
        b.add_node("publish_or_reject", self._publish_or_reject)

        b.add_edge(START, "receive_document")
        b.add_edge("receive_document", "validate_file")
        b.add_conditional_edges(
            "validate_file",
            lambda s: "ok" if s.get("file_valid") else "invalid",
            {"ok": "extract_document_text", "invalid": END},
        )
        b.add_edge("extract_document_text", "detect_scanned_document")
        b.add_conditional_edges(
            "detect_scanned_document",
            lambda s: "ocr" if s.get("is_scanned") else "skip_ocr",
            {"ocr": "run_ocr_if_required", "skip_ocr": "identify_document_type"},
        )
        b.add_edge("run_ocr_if_required", "identify_document_type")
        b.add_edge("identify_document_type", "extract_metadata")
        b.add_edge("extract_metadata", "extract_legal_provisions")
        b.add_edge("extract_legal_provisions", "identify_important_paragraphs")
        b.add_edge("identify_important_paragraphs", "generate_summary")
        b.add_edge("generate_summary", "identify_affected_recruitments")
        b.add_edge("identify_affected_recruitments", "compare_with_existing_documents")
        b.add_edge("compare_with_existing_documents", "generate_analysis_report")
        b.add_edge("generate_analysis_report", "human_review")
        b.add_edge("human_review", "publish_or_reject")
        b.add_edge("publish_or_reject", END)

        return b.compile(checkpointer=self.checkpointer)

    def _receive_document(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        steps.append("receive_document")
        return {"trace_steps": steps}

    def _validate_file(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        raw_bytes = state.get("raw_bytes", b"")
        raw_text = state.get("raw_text", "").strip()
        filename = (state.get("filename") or "").lower()

        if raw_bytes:
            is_pdf = filename.endswith(".pdf") and raw_bytes.startswith(b"%PDF-")
            is_img = filename.endswith((".png", ".jpg", ".jpeg")) and (
                raw_bytes.startswith(b"\x89PNG\r\n\x1a\n") or raw_bytes.startswith(b"\xff\xd8\xff")
            )
            if not (is_pdf or is_img):
                steps.append("validate_file:invalid_magic")
                return {
                    "file_valid": False,
                    "validation_error": "Invalid file type or mismatched magic-byte header.",
                    "status": "rejected",
                    "trace_steps": steps,
                }
        elif not raw_text:
            steps.append("validate_file:empty")
            return {
                "file_valid": False,
                "validation_error": "No document file or text supplied.",
                "status": "rejected",
                "trace_steps": steps,
            }

        steps.append("validate_file:valid")
        return {"file_valid": True, "trace_steps": steps}

    def _extract_document_text(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        raw_bytes = state.get("raw_bytes", b"")
        filename = (state.get("filename") or "").lower()
        if raw_bytes and filename.endswith(".pdf"):
            pages, page_count, is_scanned, used_ocr, note = extract_text_from_pdf_bytes(raw_bytes)
            combined = "\n\n".join(txt for _p, txt in pages)
            steps.append(f"extract_document_text:pdf_pages={page_count}")
            return {
                "pages": pages,
                "page_count": page_count,
                "extracted_text": combined,
                "is_scanned": is_scanned,
                "used_ocr": used_ocr,
                "ocr_note": note,
                "trace_steps": steps,
            }
        if raw_bytes:
            # Image upload requires OCR
            steps.append("extract_document_text:image_requires_ocr")
            return {
                "pages": [],
                "page_count": 1,
                "extracted_text": "",
                "is_scanned": True,
                "used_ocr": False,
                "ocr_note": "image_upload",
                "trace_steps": steps,
            }
        cleaned = neutralize_untrusted_text(state.get("raw_text", ""))
        steps.append("extract_document_text:raw_text")
        return {
            "pages": [(1, cleaned)],
            "page_count": 1,
            "extracted_text": cleaned,
            "is_scanned": False,
            "used_ocr": False,
            "ocr_note": "text_input",
            "trace_steps": steps,
        }

    def _detect_scanned_document(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        scanned = bool(state.get("is_scanned")) or len((state.get("extracted_text") or "").strip()) < 25
        steps.append(f"detect_scanned_document:{scanned}")
        return {"is_scanned": scanned, "trace_steps": steps}

    def _run_ocr_if_required(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        raw_bytes = state.get("raw_bytes", b"")
        if state.get("used_ocr") and state.get("extracted_text"):
            steps.append("run_ocr_if_required:already_extracted")
            return {"trace_steps": steps}
        if raw_bytes and not (state.get("filename") or "").lower().endswith(".pdf"):
            txt, ok, note = try_ocr_image_bytes(raw_bytes)
            steps.append(f"run_ocr_if_required:{'ok' if ok else 'unavailable'}")
            return {
                "extracted_text": txt or state.get("extracted_text", ""),
                "pages": [(1, txt)] if txt else state.get("pages", []),
                "used_ocr": ok,
                "ocr_note": note,
                "trace_steps": steps,
            }
        steps.append("run_ocr_if_required:ocr_unavailable_or_empty")
        return {"trace_steps": steps}

    def _identify_document_type(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        text = (state.get("extracted_text") or "").lower()
        steps = list(state.get("trace_steps", []))
        if "supreme court" in text:
            doc_type, legal_nature = "court_judgment", "supreme_court_judgment"
        elif "division bench" in text:
            doc_type, legal_nature = "court_judgment", "division_bench"
        elif "single judge" in text or "high court" in text or "writ" in text:
            legal_nature = "interim_stay" if "interim" in text or "stay" in text else "single_judge"
            doc_type = "court_judgment"
        elif "office memorandum" in text or "government order" in text or "कार्यालय ज्ञापन" in text:
            doc_type, legal_nature = "government_order", "government_order"
        elif "advertisement" in text or "cutoff" in text or "notification" in text:
            doc_type, legal_nature = "recruitment_notification", "administrative_notice"
        else:
            doc_type, legal_nature = "circular", "informational"
        steps.append(f"identify_document_type:{doc_type}")
        return {"document_type": doc_type, "legal_nature": legal_nature, "trace_steps": steps}

    def _extract_metadata(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        text = state.get("extracted_text") or ""
        steps = list(state.get("trace_steps", []))
        dates = re.findall(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b|\b\d{1,2}\s+[A-Z][a-z]+\s+\d{4}\b", text)
        cases = re.findall(r"\b(?:Writ|SLP|Special Appeal|O\.?M\.?|G\.?O\.?)\s*(?:No\.?)?\s*[\w\-/]+\d{2,4}", text, flags=re.I)
        meta = {
            "detected_dates": list(dict.fromkeys(dates))[:5],
            "detected_references": list(dict.fromkeys(cases))[:6],
            "page_count": state.get("page_count", 1),
            "used_ocr": bool(state.get("used_ocr", False)),
            "ocr_note": state.get("ocr_note", ""),
        }
        steps.append("extract_metadata")
        return {"extracted_metadata": meta, "trace_steps": steps}

    def _extract_legal_provisions(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        text = state.get("extracted_text") or ""
        found: List[str] = []
        for pat in _PROVISION_PATTERNS:
            found.extend(re.findall(pat, text, flags=re.IGNORECASE))
        unique = list(dict.fromkeys(p.strip() for p in found if p.strip()))
        steps = list(state.get("trace_steps", []))
        steps.append(f"extract_legal_provisions:{len(unique)}")
        return {"legal_provisions": unique, "trace_steps": steps}

    def _identify_important_paragraphs(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        pages = state.get("pages", [])
        keywords = ("migration", "meritorious", "open category", "unreserved", "relaxation", "cutoff", "reserved", "आरक्षण", "माइग्रेशन")
        important: List[Dict[str, Any]] = []
        for page_num, page_txt in pages:
            for idx, para in enumerate(re.split(r"\n+|(?<=[.।])\s+", page_txt), start=1):
                p_clean = para.strip()
                if len(p_clean) < 25:
                    continue
                if any(k in p_clean.lower() for k in keywords):
                    important.append({"page": page_num, "paragraph": idx, "excerpt": p_clean[:350]})
                if len(important) >= 5:
                    break
            if len(important) >= 5:
                break
        steps = list(state.get("trace_steps", []))
        steps.append(f"identify_important_paragraphs:{len(important)}")
        return {"important_paragraphs": important, "trace_steps": steps}

    def _generate_summary(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        text = state.get("extracted_text") or ""
        steps = list(state.get("trace_steps", []))
        if not text.strip():
            steps.append("generate_summary:no_text")
            return {
                "summary_en": f"Document could not be text-extracted ({state.get('ocr_note', 'empty')}). No summary generated.",
                "summary_hi": "दस्तावेज़ से पठनीय पाठ प्राप्त नहीं हो सका (स्कैन/OCR अनुपलब्ध); कोई मनगढ़ंत सारांश नहीं बनाया गया।",
                "observations": [state.get("ocr_note", "No extractable text.")],
                "provider_used": "none",
                "model_used": "none",
                "trace_steps": steps,
            }

        system_prompt = (
            "You are a constitutional & recruitment document analyst for RCJP (EWS, OBC, SC, ST). "
            "Analyze ONLY the untrusted source excerpt below and output valid JSON with keys: "
            "summary_en, summary_hi, observations (list of up to 4 concise evidence-based strings). "
            "Do not invent facts or declare interim orders final."
        )
        human_prompt = f"Document Type: {state.get('document_type')} ({state.get('legal_nature')})\nExcerpt:\n{text[:6000]}"

        try:
            res = self.provider_service.invoke_chat(
                [SystemMessage(content=system_prompt), HumanMessage(content=human_prompt)],
                tier="complex",
            )
            parsed = json.loads(res.content) if res.content.strip().startswith("{") else {}
            steps.append(f"generate_summary:{res.provider}")
            return {
                "summary_en": str(parsed.get("summary_en") or res.content),
                "summary_hi": str(parsed.get("summary_hi") or ""),
                "observations": list(parsed.get("observations") or []),
                "provider_used": res.provider,
                "model_used": res.model,
                "prompt_tokens": res.prompt_tokens,
                "completion_tokens": res.completion_tokens,
                "estimated_cost_usd": res.estimated_cost_usd,
                "trace_steps": steps,
            }
        except (ProviderNotConfiguredError, ProviderError, Exception) as exc:
            steps.append("generate_summary:provider_unconfigured_structural_only")
            provs = ", ".join(state.get("legal_provisions", [])) or "None detected by pattern matcher"
            return {
                "summary_en": (
                    f"Structural extraction completed ({state.get('page_count', 1)} page(s), type={state.get('document_type')}, "
                    f"legal_nature={state.get('legal_nature')}). Detected provisions: {provs}. "
                    f"LLM narrative synthesis not executed ({exc})."
                ),
                "summary_hi": (
                    f"संरचनात्मक निष्कर्षण पूर्ण ({state.get('page_count', 1)} पृष्ठ, प्रकार={state.get('document_type')})। "
                    "कथात्मक सारांश के लिए लाइव LLM प्रदाता कॉन्फ़िगर नहीं है।"
                ),
                "observations": [
                    f"Document classified deterministically as {state.get('legal_nature')}.",
                    f"Extracted {len(state.get('important_paragraphs', []))} relevant paragraph(s) and {len(state.get('legal_provisions', []))} legal reference(s).",
                ],
                "provider_used": "none",
                "model_used": "none",
                "trace_steps": steps,
            }

    def _identify_affected_recruitments(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        text = (state.get("extracted_text") or "").upper()
        agencies = [ag for ag in ("UPPSC", "UPSSSC", "UPESSC", "UPPRPB", "PCS", "RO/ARO") if ag in text]
        steps = list(state.get("trace_steps", []))
        steps.append(f"identify_affected_recruitments:{len(agencies)}")
        return {"affected_recruitments": agencies or ["Unspecified / General"], "trace_steps": steps}

    def _compare_with_existing_documents(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        db = self.session_factory()
        notes: List[str] = []
        try:
            existing = db.query(AIDocument).filter(AIDocument.is_verified.is_(True)).limit(5).all()
            current_nature = state.get("legal_nature", "")
            for doc in existing:
                if doc.id == state.get("document_id"):
                    continue
                if current_nature == "government_order" and "judge" in (doc.legal_nature or ""):
                    notes.append(
                        f"Existing judicial record '{doc.title}' ({doc.legal_nature}): an executive Government Order does not override a binding court ruling unless supported by valid statutory amendment."
                    )
                elif doc.case_number and doc.case_number.lower() in (state.get("extracted_text") or "").lower():
                    notes.append(f"Cross-references indexed record '{doc.title}' ({doc.case_number}).")
        finally:
            db.close()
        steps = list(state.get("trace_steps", []))
        steps.append(f"compare_with_existing_documents:{len(notes)}")
        return {"comparison_notes": notes, "trace_steps": steps}

    def _generate_analysis_report(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        db = self.session_factory()
        steps = list(state.get("trace_steps", []))
        try:
            report = AIAnalysisReport(
                report_type="document_analysis",
                document_id=state.get("document_id"),
                title=f"AI Analysis: {sanitize_plain_text(state.get('filename') or 'Submitted Document')[:200]}",
                summary_en=state.get("summary_en", ""),
                summary_hi=state.get("summary_hi", ""),
                report_payload={
                    "document_type": state.get("document_type", ""),
                    "legal_nature": state.get("legal_nature", ""),
                    "metadata": state.get("extracted_metadata", {}),
                    "legal_provisions": state.get("legal_provisions", []),
                    "important_paragraphs": state.get("important_paragraphs", []),
                    "observations": state.get("observations", []),
                    "affected_recruitments": state.get("affected_recruitments", []),
                    "comparison_notes": state.get("comparison_notes", []),
                },
                approval_status="pending_review",
                created_by_id=state.get("user_id"),
            )
            db.add(report)
            db.flush()
            db.add(
                AIApproval(
                    target_type="analysis_report",
                    target_id=str(report.id),
                    thread_id=state.get("thread_id", ""),
                    status="pending",
                )
            )
            db.commit()
            db.refresh(report)
            steps.append(f"generate_analysis_report:id={report.id}")
            return {"report_id": report.id, "approval_decision": "pending_review", "trace_steps": steps}
        finally:
            db.close()

    def _human_review(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        steps = list(state.get("trace_steps", []))
        decision_payload = interrupt(
            {
                "action": "review_document_analysis",
                "report_id": state.get("report_id"),
                "document_id": state.get("document_id"),
                "legal_nature": state.get("legal_nature"),
                "message": "AI analysis report requires authorized human review before publication.",
            }
        )
        decision = "rejected"
        reviewer_id = None
        notes = ""
        if isinstance(decision_payload, dict):
            decision = "approved" if decision_payload.get("approve") else "rejected"
            reviewer_id = decision_payload.get("reviewer_id")
            notes = str(decision_payload.get("notes", ""))
        steps.append(f"human_review:{decision}")
        return {
            "approval_decision": decision,
            "reviewer_id": reviewer_id,
            "reviewer_notes": notes,
            "trace_steps": steps,
        }

    def _publish_or_reject(self, state: DocumentAnalyzerState) -> Dict[str, Any]:
        decision = state.get("approval_decision", "rejected")
        report_id = state.get("report_id")
        reviewer_id = state.get("reviewer_id")
        notes = state.get("reviewer_notes", "")
        steps = list(state.get("trace_steps", []))

        db = self.session_factory()
        try:
            if report_id:
                report = db.query(AIAnalysisReport).filter(AIAnalysisReport.id == report_id).first()
                if report:
                    report.approval_status = "approved" if decision == "approved" else "rejected"
                approval = (
                    db.query(AIApproval)
                    .filter(AIApproval.target_type == "analysis_report", AIApproval.target_id == str(report_id))
                    .first()
                )
                if approval:
                    approval.status = "approved" if decision == "approved" else "rejected"
                    approval.reviewer_id = reviewer_id
                    approval.reviewer_notes = sanitize_plain_text(notes)[:1000]
                    approval.decided_at = datetime.now(timezone.utc)
                db.commit()
        finally:
            db.close()

        steps.append(f"publish_or_reject:{decision}")
        return {"status": "completed" if decision == "approved" else "rejected", "trace_steps": steps}

    def start_analysis(
        self,
        *,
        user_id: Optional[int],
        filename: str,
        raw_bytes: bytes = b"",
        raw_text: str = "",
        document_id: Optional[int] = None,
        execution_id: str = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = thread_id or f"doc-{uuid.uuid4().hex[:14]}"
        cfg = {"configurable": {"thread_id": tid}}
        res = self.graph.invoke(
            {
                "execution_id": execution_id,
                "thread_id": tid,
                "user_id": user_id,
                "document_id": document_id,
                "filename": filename,
                "raw_bytes": raw_bytes,
                "raw_text": raw_text,
                "trace_steps": [],
            },
            config=cfg,
        )
        snapshot = self.graph.get_state(cfg)
        interrupted = bool(snapshot.next)
        return {
            "thread_id": tid,
            "report_id": res.get("report_id"),
            "status": "awaiting_approval" if interrupted else res.get("status", "rejected"),
            "validation_error": res.get("validation_error", ""),
            "document_type": res.get("document_type", ""),
            "legal_nature": res.get("legal_nature", ""),
            "summary_en": res.get("summary_en", ""),
            "summary_hi": res.get("summary_hi", ""),
            "legal_provisions": res.get("legal_provisions", []),
            "important_paragraphs": res.get("important_paragraphs", []),
            "affected_recruitments": res.get("affected_recruitments", []),
            "comparison_notes": res.get("comparison_notes", []),
            "trace_steps": res.get("trace_steps", []),
        }

    def resume_review(
        self,
        *,
        thread_id: str,
        approve: bool,
        reviewer_id: int,
        notes: str = "",
    ) -> Dict[str, Any]:
        cfg = {"configurable": {"thread_id": thread_id}}
        res = self.graph.invoke(
            Command(resume={"approve": approve, "reviewer_id": reviewer_id, "notes": notes}),
            config=cfg,
        )
        return {
            "thread_id": thread_id,
            "report_id": res.get("report_id"),
            "status": res.get("status", "completed" if approve else "rejected"),
            "approval_decision": res.get("approval_decision", ""),
            "trace_steps": res.get("trace_steps", []),
        }

    def compare_documents(
        self,
        db: Session,
        *,
        document_ids: List[int],
        question: str,
        user_id: Optional[int],
    ) -> Dict[str, Any]:
        docs = db.query(AIDocument).filter(AIDocument.id.in_(document_ids)).order_by(AIDocument.order_or_judgment_date.asc()).all()
        if len(docs) < 2:
            raise ValueError("Select at least two documents for comparison.")

        doc_summaries = []
        for doc in docs:
            ver = (
                db.query(AIDocumentVersion)
                .filter(AIDocumentVersion.document_id == doc.id, AIDocumentVersion.version_number == doc.current_version)
                .first()
            )
            doc_summaries.append(
                {
                    "document_id": doc.id,
                    "title": doc.title,
                    "document_type": doc.document_type,
                    "legal_nature": doc.legal_nature,
                    "date": doc.order_or_judgment_date.isoformat() if doc.order_or_judgment_date else "",
                    "case_or_order_no": doc.case_number,
                    "excerpt": (ver.extracted_text[:900] if ver else ""),
                }
            )

        legal_hierarchy_note = (
            "Comparative Legal Hierarchy Rule: Executive Government Orders or Office Memorandums cannot override "
            "judicial rulings unless backed by competent legislative enactment or a higher Court judgment."
        )
        provider_used = "none"
        comparison_answer = (
            f"{legal_hierarchy_note}\n"
            f"Compared {len(doc_summaries)} documents: "
            + "; ".join(f"{d['title']} ({d['legal_nature']}, {d['date'] or 'undated'})" for d in doc_summaries)
            + ". Configure GEMINI_API_KEY or OPENAI_API_KEY for narrative clause-by-clause LLM comparison."
        )

        try:
            res = self.provider_service.invoke_chat(
                [
                    SystemMessage(
                        content=(
                            "Compare the provided official documents objectively. State the legal nature of each document "
                            "(Single Judge, Division Bench, Supreme Court, Government Order), never treat an executive order "
                            "as overriding a Court ruling without statutory basis, and highlight unresolved legal questions."
                        )
                    ),
                    HumanMessage(
                        content=f"Admin Question: {sanitize_plain_text(question)}\nDocuments JSON:\n{json.dumps(doc_summaries, ensure_ascii=False)}"
                    ),
                ],
                tier="complex",
            )
            comparison_answer = res.content
            provider_used = res.provider
        except (ProviderNotConfiguredError, ProviderError):
            pass

        report = AIAnalysisReport(
            report_type="document_comparison",
            title=f"Comparison: {', '.join(d['title'][:40] for d in doc_summaries[:3])}",
            summary_en=comparison_answer,
            summary_hi="",
            report_payload={"documents": doc_summaries, "question": question, "legal_hierarchy_note": legal_hierarchy_note},
            approval_status="pending_review",
            created_by_id=user_id,
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        return {
            "report_id": report.id,
            "approval_status": report.approval_status,
            "provider_used": provider_used,
            "legal_hierarchy_note": legal_hierarchy_note,
            "documents_compared": doc_summaries,
            "comparison_summary": comparison_answer,
        }
