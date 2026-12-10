from __future__ import annotations

import hashlib
import io
import re
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from pypdf import PdfReader
from sqlalchemy.orm import Session

from app.ai.guardrails import neutralize_untrusted_text, validate_safe_external_url
from app.ai.providers import ModelProviderService
from app.core.security import sanitize_plain_text
from app.models import CourtJudgment, GovernmentOrder, LegalArticle, RecruitmentCase
from app.models.ai import (
    AIApproval,
    AIDocument,
    AIDocumentChunk,
    AIDocumentVersion,
    AIEmbedding,
)


def try_ocr_image_bytes(image_bytes: bytes) -> Tuple[str, bool, str]:
    """
    Attempt OCR using pytesseract + Pillow if available on the host.
    Returns (extracted_text, used_ocr, status_note) without fabricating text if unavailable.
    """
    try:
        from PIL import Image
        import pytesseract  # type: ignore[import-not-found]
    except ImportError:
        return (
            "",
            False,
            "OCR dependency (pytesseract / Tesseract binary) is not installed; upload a text-searchable PDF or run external OCR.",
        )

    try:
        img = Image.open(io.BytesIO(image_bytes))
        text = pytesseract.image_to_string(img) or ""
        cleaned = neutralize_untrusted_text(text)
        return (cleaned, True, "ocr_completed")
    except Exception as exc:
        return ("", False, f"OCR execution failed safely: {exc}")


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> Tuple[List[Tuple[int, str]], int, bool, bool, str]:
    """
    Extract per-page text from a PDF byte payload using pypdf and detect scanned PDFs.
    Returns (pages, page_count, is_scanned, used_ocr, extraction_note).
    """
    reader = PdfReader(io.BytesIO(pdf_bytes))
    page_count = len(reader.pages)
    pages: List[Tuple[int, str]] = []
    total_chars = 0

    for idx, page in enumerate(reader.pages, start=1):
        raw_txt = page.extract_text() or ""
        cleaned = neutralize_untrusted_text(re.sub(r"[ \t]+", " ", raw_txt).strip())
        total_chars += len(cleaned)
        if cleaned:
            pages.append((idx, cleaned))

    is_scanned = page_count > 0 and total_chars < max(30, page_count * 25)
    used_ocr = False
    note = "text_extracted"

    if is_scanned:
        # Inspect embedded page images if OCR library is present
        ocr_collected: List[Tuple[int, str]] = []
        ocr_note = "scanned_pdf_detected_ocr_pending"
        for idx, page in enumerate(reader.pages, start=1):
            images = getattr(page, "images", []) or []
            for img_obj in images[:2]:
                txt, ok, img_note = try_ocr_image_bytes(img_obj.data)
                if ok and txt:
                    used_ocr = True
                    ocr_collected.append((idx, txt))
                else:
                    ocr_note = img_note
        if ocr_collected:
            pages = ocr_collected
            note = "scanned_pdf_ocr_extracted"
        else:
            note = ocr_note

    return pages, page_count, is_scanned, used_ocr, note


def chunk_pages(
    pages: List[Tuple[int, str]],
    *,
    chunk_size: int = 750,
    overlap: int = 100,
) -> List[Dict[str, Any]]:
    """Split extracted pages into paragraph-referenced overlapping chunks."""
    chunks: List[Dict[str, Any]] = []
    chunk_idx = 0

    for page_num, page_text in pages:
        paragraphs = [p.strip() for p in re.split(r"\n{2,}|(?<=[.!?।])\s+(?=[A-Z\u0900-\u097F])", page_text) if p.strip()]
        if not paragraphs:
            paragraphs = [page_text.strip()] if page_text.strip() else []

        para_num = 1
        buffer = ""
        for para in paragraphs:
            if len(buffer) + len(para) + 1 <= chunk_size:
                buffer = f"{buffer} {para}".strip()
            else:
                if buffer:
                    chunks.append(
                        {
                            "chunk_index": chunk_idx,
                            "page_number": page_num,
                            "paragraph_ref": f"Page {page_num}, Para {para_num}",
                            "content": buffer,
                        }
                    )
                    chunk_idx += 1
                    para_num += 1
                tail = buffer[-overlap:] if overlap and len(buffer) > overlap else ""
                buffer = f"{tail} {para}".strip() if len(para) < chunk_size else para[:chunk_size]
                if len(para) >= chunk_size:
                    # Slice oversized single paragraphs cleanly
                    pos = 0
                    while pos < len(para):
                        part = para[pos : pos + chunk_size].strip()
                        if part:
                            chunks.append(
                                {
                                    "chunk_index": chunk_idx,
                                    "page_number": page_num,
                                    "paragraph_ref": f"Page {page_num}, Para {para_num}",
                                    "content": part,
                                }
                            )
                            chunk_idx += 1
                            para_num += 1
                        pos += max(1, chunk_size - overlap)
                    buffer = ""
        if buffer:
            chunks.append(
                {
                    "chunk_index": chunk_idx,
                    "page_number": page_num,
                    "paragraph_ref": f"Page {page_num}, Para {para_num}",
                    "content": buffer,
                }
            )
            chunk_idx += 1

    return chunks


class KnowledgeCentreService:
    """Manages ingestion, verification gates, embedding indexing, versioning, and archiving."""

    @staticmethod
    def _unique_slug(db: Session, base: str) -> str:
        clean = re.sub(r"[^a-z0-9]+", "-", (base or "ai-doc").lower()).strip("-")[:140] or "ai-doc"
        candidate = clean
        if db.query(AIDocument).filter(AIDocument.slug == candidate).first():
            candidate = f"{clean}-{uuid.uuid4().hex[:6]}"
        return candidate

    def ingest_text_or_pdf(
        self,
        db: Session,
        *,
        title: str,
        document_type: str,
        issuing_authority: str,
        uploaded_by_id: Optional[int],
        recruitment_name: str = "",
        order_or_judgment_date: Optional[date] = None,
        case_number: str = "",
        court_name: str = "",
        official_url: str = "",
        legal_nature: str = "informational",
        raw_text: str = "",
        pdf_bytes: Optional[bytes] = None,
        storage_path: str = "",
        auto_verify: bool = False,
    ) -> tuple[AIDocument, AIDocumentVersion, str]:
        ok_url, url_err = validate_safe_external_url(official_url)
        if not ok_url:
            raise ValueError(url_err)

        pages: List[Tuple[int, str]] = []
        page_count = 1
        used_ocr = False
        extraction_note = "manual_text"

        if pdf_bytes:
            file_hash = hashlib.sha256(pdf_bytes).hexdigest()
            pages, page_count, _is_scanned, used_ocr, extraction_note = extract_text_from_pdf_bytes(pdf_bytes)
            combined_text = "\n\n".join(txt for _p, txt in pages)
        else:
            combined_text = neutralize_untrusted_text(raw_text)
            file_hash = hashlib.sha256(combined_text.encode("utf-8")).hexdigest()
            if combined_text:
                pages = [(1, combined_text)]

        status = "verified" if auto_verify else "awaiting_verification"
        doc = AIDocument(
            slug=self._unique_slug(db, title),
            title=sanitize_plain_text(title)[:300],
            document_type=sanitize_plain_text(document_type)[:80],
            issuing_authority=sanitize_plain_text(issuing_authority)[:180],
            recruitment_name=sanitize_plain_text(recruitment_name)[:180],
            order_or_judgment_date=order_or_judgment_date,
            case_number=sanitize_plain_text(case_number)[:140],
            court_name=sanitize_plain_text(court_name)[:140],
            official_url=official_url.strip()[:500],
            legal_nature=sanitize_plain_text(legal_nature)[:60] or "informational",
            status=status,
            is_verified=auto_verify,
            current_version=1,
            uploaded_by_id=uploaded_by_id,
            verified_by_id=uploaded_by_id if auto_verify else None,
        )
        db.add(doc)
        db.flush()

        ver = AIDocumentVersion(
            document_id=doc.id,
            version_number=1,
            storage_path=storage_path[:300],
            file_hash_sha256=file_hash,
            extracted_text=combined_text,
            page_count=max(1, page_count),
            used_ocr=used_ocr,
        )
        db.add(ver)
        db.commit()
        db.refresh(doc)
        db.refresh(ver)
        return doc, ver, extraction_note

    def verify_document(
        self,
        db: Session,
        *,
        doc_id: int,
        reviewer_id: int,
        approve: bool,
        notes: str = "",
    ) -> AIDocument:
        doc = db.query(AIDocument).filter(AIDocument.id == doc_id).first()
        if not doc:
            raise LookupError("AI document not found.")

        doc.is_verified = bool(approve)
        doc.verified_by_id = reviewer_id
        doc.status = "verified" if approve else "rejected"
        db.add(
            AIApproval(
                target_type="ai_document",
                target_id=str(doc.id),
                status="approved" if approve else "rejected",
                reviewer_id=reviewer_id,
                reviewer_notes=sanitize_plain_text(notes)[:1000],
                decided_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
        db.refresh(doc)
        return doc

    def index_document(
        self,
        db: Session,
        *,
        doc_id: int,
        provider_service: Optional[ModelProviderService] = None,
    ) -> Dict[str, Any]:
        doc = db.query(AIDocument).filter(AIDocument.id == doc_id).first()
        if not doc:
            raise LookupError("AI document not found.")
        if not doc.is_verified or doc.status not in {"verified", "indexed"}:
            raise PermissionError("Only human-verified documents may enter the trusted AI legal knowledge base.")

        ver = (
            db.query(AIDocumentVersion)
            .filter(
                AIDocumentVersion.document_id == doc.id,
                AIDocumentVersion.version_number == doc.current_version,
            )
            .first()
        )
        if not ver or not ver.extracted_text.strip():
            raise ValueError("Document version has no extractable text to index (run OCR or upload text PDF).")

        # Remove previous chunks for idempotent reindexing
        old_chunks = db.query(AIDocumentChunk).filter(AIDocumentChunk.version_id == ver.id).all()
        for ch in old_chunks:
            db.delete(ch)
        db.flush()

        raw_pages = [(idx + 1, part.strip()) for idx, part in enumerate(ver.extracted_text.split("\n\n")) if part.strip()]
        if not raw_pages:
            raw_pages = [(1, ver.extracted_text.strip())]
        chunk_dicts = chunk_pages(raw_pages)

        svc = provider_service or ModelProviderService()
        provider_used, model_name, vectors = svc.embed_texts(
            [c["content"] for c in chunk_dicts],
            allow_local_fallback=True,
        )

        for c_dict, vec in zip(chunk_dicts, vectors):
            chunk = AIDocumentChunk(
                document_id=doc.id,
                version_id=ver.id,
                chunk_index=c_dict["chunk_index"],
                page_number=c_dict["page_number"],
                paragraph_ref=c_dict["paragraph_ref"],
                content=c_dict["content"],
                metadata_json={
                    "title": doc.title,
                    "document_type": doc.document_type,
                    "legal_nature": doc.legal_nature,
                    "issuing_authority": doc.issuing_authority,
                    "recruitment_name": doc.recruitment_name,
                    "case_number": doc.case_number,
                    "court_name": doc.court_name,
                    "official_url": doc.official_url,
                },
            )
            db.add(chunk)
            db.flush()
            db.add(
                AIEmbedding(
                    chunk_id=chunk.id,
                    provider=provider_used,
                    model_name=model_name,
                    dimensions=len(vec),
                    vector_json=vec,
                )
            )

        doc.status = "indexed"
        db.commit()
        return {
            "document_id": doc.id,
            "chunks_indexed": len(chunk_dicts),
            "embedding_provider": provider_used,
            "embedding_model": model_name,
            "status": doc.status,
        }

    def archive_document(self, db: Session, *, doc_id: int) -> AIDocument:
        doc = db.query(AIDocument).filter(AIDocument.id == doc_id).first()
        if not doc:
            raise LookupError("AI document not found.")
        doc.status = "archived"
        doc.is_verified = False
        db.commit()
        db.refresh(doc)
        return doc

    def sync_platform_corpus(
        self,
        db: Session,
        *,
        admin_user_id: Optional[int],
        provider_service: Optional[ModelProviderService] = None,
    ) -> Dict[str, int]:
        """
        Sync published CourtJudgments, GovernmentOrders, LegalArticles, and RecruitmentCases
        into verified & indexed AIDocument records idempotently.
        """
        synced = 0
        skipped = 0

        def _ensure_indexed(
            *,
            slug: str,
            title: str,
            doc_type: str,
            authority: str,
            recruitment: str,
            dt: Optional[date],
            case_no: str,
            court: str,
            url: str,
            legal_nature: str,
            text_body: str,
        ) -> None:
            nonlocal synced, skipped
            existing = db.query(AIDocument).filter(AIDocument.slug == slug).first()
            if existing and existing.status == "indexed":
                skipped += 1
                return
            if not existing:
                doc = AIDocument(
                    slug=slug,
                    title=title[:300],
                    document_type=doc_type,
                    issuing_authority=authority[:180],
                    recruitment_name=recruitment[:180],
                    order_or_judgment_date=dt,
                    case_number=case_no[:140],
                    court_name=court[:140],
                    official_url=url[:500],
                    legal_nature=legal_nature,
                    status="verified",
                    is_verified=True,
                    current_version=1,
                    uploaded_by_id=admin_user_id,
                    verified_by_id=admin_user_id,
                )
                db.add(doc)
                db.flush()
                cleaned = neutralize_untrusted_text(text_body)
                db.add(
                    AIDocumentVersion(
                        document_id=doc.id,
                        version_number=1,
                        file_hash_sha256=hashlib.sha256(cleaned.encode("utf-8")).hexdigest(),
                        extracted_text=cleaned,
                        page_count=1,
                        used_ocr=False,
                    )
                )
                db.commit()
                self.index_document(db, doc_id=doc.id, provider_service=provider_service)
                synced += 1
            elif existing.is_verified:
                self.index_document(db, doc_id=existing.id, provider_service=provider_service)
                synced += 1

        for j in db.query(CourtJudgment).filter(CourtJudgment.is_published.is_(True)).all():
            bench_low = (j.bench or "").lower()
            court_low = (j.court or "").lower()
            if "supreme" in court_low:
                nature = "pending_appeal" if j.is_disputed_or_pending_appeal else "supreme_court_judgment"
            elif "division" in bench_low:
                nature = "pending_appeal" if j.is_disputed_or_pending_appeal else "division_bench"
            elif "single" in bench_low:
                nature = "single_judge_under_appeal" if j.is_disputed_or_pending_appeal else "single_judge"
            else:
                nature = "pending_litigation" if j.is_disputed_or_pending_appeal else "court_judgment"

            body = (
                f"Judgment: {j.title_en} ({j.title_hi})\n"
                f"Court: {j.court} | Bench: {j.bench} | Case Number: {j.case_number} | Date: {j.judgment_date}\n\n"
                f"Summary (EN): {j.summary_en}\n\nSummary (HI): {j.summary_hi}\n\n"
                f"Key Legal Principle: {j.key_principle_en}\n{j.key_principle_hi}\n\n"
                f"Current Legal Status Note: {j.status_note_en} {j.status_note_hi}"
            )
            _ensure_indexed(
                slug=f"platform-judgment-{j.slug}"[:180],
                title=f"{j.case_number}: {j.title_en}",
                doc_type="court_judgment",
                authority=j.court,
                recruitment="UPPSC Recruitment",
                dt=j.judgment_date,
                case_no=j.case_number,
                court=j.court,
                url=j.official_url or f"/judgments/?case={j.slug}",
                legal_nature=nature,
                text_body=body,
            )

        for go in db.query(GovernmentOrder).filter(GovernmentOrder.is_published.is_(True)).all():
            body = (
                f"Government Order / Office Memorandum: {go.title_en} ({go.title_hi})\n"
                f"Authority: {go.authority} | Order Number: {go.order_number} | Issue Date: {go.issue_date}\n\n"
                f"Summary (EN): {go.summary_en}\n\nSummary (HI): {go.summary_hi}\n\n"
                f"Relevance Note: {go.relevance_note_en} {go.relevance_note_hi}"
            )
            _ensure_indexed(
                slug=f"platform-go-{go.slug}"[:180],
                title=f"{go.order_number}: {go.title_en}",
                doc_type="government_order",
                authority=go.authority,
                recruitment="UPPSC Recruitment",
                dt=go.issue_date,
                case_no=go.order_number,
                court="",
                url=go.official_url or f"/government-orders/?order={go.slug}",
                legal_nature="government_order",
                text_body=body,
            )

        for art in db.query(LegalArticle).filter(LegalArticle.is_published.is_(True)).all():
            body = f"{art.title_en}\n{art.title_hi}\n\n{art.body_en}\n\n{art.body_hi}"
            _ensure_indexed(
                slug=f"platform-law-{art.slug}"[:180],
                title=art.title_en,
                doc_type="statute_explainer",
                authority="RCJP Verified Legal Knowledge Base",
                recruitment="UPPSC / UP Reservation Act 1994",
                dt=None,
                case_no="",
                court="",
                url="/know-the-law/",
                legal_nature="statute",
                text_body=body,
            )

        for rc in db.query(RecruitmentCase).filter(RecruitmentCase.is_published.is_(True)).all():
            body = (
                f"Recruitment Case: {rc.exam_name} ({rc.exam_name_hi}) | Advt: {rc.advertisement_no} | Year: {rc.recruitment_year}\n"
                f"Stage: {rc.stage} | Appeal Status: {rc.appeal_status}\n\n"
                f"Dispute Summary: {rc.dispute_summary_en}\n{rc.dispute_summary_hi}\n\n"
                f"Legal Status: {rc.legal_status_en}\n{rc.legal_status_hi}\n\n"
                f"Unresolved Questions: {rc.unresolved_questions_en}\n{rc.unresolved_questions_hi}"
            )
            _ensure_indexed(
                slug=f"platform-case-{rc.slug}"[:180],
                title=f"{rc.exam_name} ({rc.advertisement_no})",
                doc_type="recruitment_case",
                authority="UPPSC / Judicial Tracker",
                recruitment=rc.exam_name,
                dt=rc.verified_update_date,
                case_no=rc.advertisement_no,
                court="",
                url=f"/case-tracker/{rc.slug}/",
                legal_nature="pending_litigation",
                text_body=body,
            )

        return {"synced": synced, "skipped": skipped}
