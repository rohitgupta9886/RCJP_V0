from __future__ import annotations

import io
from reportlab.pdfgen import canvas

from app.ai.providers import LLMCallResult, ModelProviderService
from app.ai.rag.ingestion import KnowledgeCentreService, chunk_pages, extract_text_from_pdf_bytes
from app.ai.rag.retrieval import retrieve_verified_chunks
from app.ai.workflows import (
    ContentAssistantGraph,
    DocumentAnalyzerGraph,
    GrievanceAssistantGraph,
    LegalAssistantGraph,
    NewsMonitorGraph,
    PetitionAssistantGraph,
    RecruitmentAnalyzerGraph,
    build_memorandum_pdf_bytes,
)


def _make_pdf_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(50, 760, text)
    c.save()
    return buf.getvalue()


def test_pdf_extraction_scanned_detection_and_chunking():
    pdf_ok = _make_pdf_bytes(
        "Allahabad High Court Single Judge order on 9 January 2020 Office Memorandum and UPPSC MRC merit migration."
    )
    pages, page_count, is_scanned, _used_ocr, note = extract_text_from_pdf_bytes(pdf_ok)
    assert page_count == 1
    assert is_scanned is False
    assert note == "text_extracted"
    assert "Office Memorandum" in pages[0][1]

    chunks = chunk_pages(pages, chunk_size=60, overlap=10)
    assert len(chunks) >= 2
    assert chunks[0]["page_number"] == 1
    assert chunks[0]["paragraph_ref"].startswith("Page 1, Para")

    # Empty-text blank PDF triggers scanned_pdf detection cleanly without crash or fabricated OCR
    blank_pdf = _make_pdf_bytes("")
    _p2, cnt2, is_scanned2, used_ocr2, note2 = extract_text_from_pdf_bytes(blank_pdf)
    assert cnt2 == 1
    assert is_scanned2 is True
    assert used_ocr2 is False
    assert "scanned" in note2


def test_rag_verification_gate_and_legal_assistant_missing_evidence(test_env, monkeypatch):
    _c, session_cls, _u = test_env
    db = session_cls()
    svc = KnowledgeCentreService()
    try:
        # Ingest unverified document -> must NEVER be indexed or retrieved
        doc, _ver, _note = svc.ingest_text_or_pdf(
            db,
            title="Unverified Secret Memo XYZ",
            document_type="government_order",
            issuing_authority="Test Dept",
            uploaded_by_id=None,
            raw_text="Special unverified secret rule alpha-999-zebra for testing isolation.",
            auto_verify=False,
        )
        try:
            svc.index_document(db, doc_id=doc.id)
            assert False, "Unverified doc must not be indexable"
        except PermissionError:
            pass

        hits = retrieve_verified_chunks(db, query="alpha-999-zebra")
        assert hits == []

        # Missing evidence test on LegalAssistantGraph
        la = LegalAssistantGraph(session_factory=session_cls)
        out_missing = la.invoke("Explain Jupiter moon planetary tax law 2099")
        assert out_missing["status"] == "insufficient_evidence"
        assert "Insufficient verified legal documents" in out_missing["response_text"]

        # Grounded bilingual synthesis with mocked LLM on verified corpus
        monkeypatch.setattr(
            ModelProviderService,
            "invoke_chat",
            lambda self, messages, **kw: LLMCallResult(
                content="Direct Answer: UPPSC merit migration depends on stage-wise rules and pending appeals.",
                provider="gemini",
                model="gemini-2.5-flash",
                prompt_tokens=80,
                completion_tokens=30,
                estimated_cost_usd=0.00003,
                latency_ms=15,
            ),
        )
        out_en = la.invoke("Explain 9 January 2020 UPPSC Office Memorandum and Single Judge appeal")
        assert out_en["status"] == "completed"
        assert len(out_en["citations"]) >= 1
        assert "not final" in out_en["citations"][0]["legal_nature"].lower() or "appeal" in out_en["response_text"].lower()
    finally:
        db.close()


def test_document_analyzer_hitl_and_recruitment_deterministic_math(test_env):
    _c, session_cls, _u = test_env

    # Phase 3: DocumentAnalyzerGraph HITL interrupt & resume
    da = DocumentAnalyzerGraph(session_factory=session_cls)
    pdf_bytes = _make_pdf_bytes(
        "Office Memorandum dated 9 January 2020 regarding UPPSC PCS preliminary cutoff and Section 3 of 1994 Act."
    )
    started = da.start_analysis(user_id=None, filename="om_2020.pdf", raw_bytes=pdf_bytes)
    assert started["status"] == "awaiting_approval"
    assert started["report_id"] is not None
    assert started["document_type"] == "government_order"
    assert len(started["legal_provisions"]) >= 1

    resumed = da.resume_review(thread_id=started["thread_id"], approve=True, reviewer_id=1, notes="Verified accurate")
    assert resumed["status"] == "completed"
    assert resumed["approval_decision"] == "approved"

    # Phase 4: RecruitmentAnalyzerGraph deterministic math
    ra = RecruitmentAnalyzerGraph(session_factory=session_cls)
    rec = ra.analyze(
        user_id=None,
        exam_name="UPPSC PCS 2024",
        stage="preliminary",
        structured_rows=[
            {"category": "General", "cutoff": 110.0, "vacancies": 100},
            {"category": "OBC", "cutoff": 118.0, "vacancies": 60},
            {"category": "SC", "cutoff": 102.0, "vacancies": 40},
        ],
    )
    assert rec["status"] == "awaiting_approval"
    assert rec["statistics"]["open_cutoff"] == 110.0
    assert rec["statistics"]["total_vacancies"] == 200
    assert rec["statistics"]["per_category"]["OBC"]["diff_vs_open"] == 8.0
    assert rec["statistics"]["per_category"]["OBC"]["vacancy_share_pct"] == 30.0
    assert len(rec["anomalies"]["potential_inconsistencies"]) == 1
    assert len(rec["clarification_questions"]) == 1
    assert "EWS" in rec["anomalies"]["missing_data"][0]
    assert rec["visualizations"]["cutoff_bar_chart"]["labels"] == ["OPEN", "OBC", "SC"]


def test_grievance_content_petition_pdf_and_news_monitor_workflows(test_env):
    _c, session_cls, _u = test_env

    # Phase 5: GrievanceAssistantGraph
    ga = GrievanceAssistantGraph(session_factory=session_cls)
    g_start = ga.start_draft(
        user_id=None,
        raw_input="UPPSC PCS 2024 Preliminary examination cutoff was higher for OBC than General without clarification.",
    )
    assert g_start["status"] == "awaiting_approval"
    assert g_start["draft_id"] is not None
    assert g_start["structured_draft"]["agency"] == "UPPSC"
    assert g_start["structured_draft"]["stage"] == "Preliminary"
    assert "disclaimer" in g_start["structured_draft"]
    g_done = ga.resume_review(thread_id=g_start["thread_id"], approve=True, reviewer_id=1)
    assert g_done["status"] == "completed"

    # Phase 6: ContentAssistantGraph & PetitionAssistantGraph + ReportLab PDF
    ca = ContentAssistantGraph(session_factory=session_cls)
    c_start = ca.start_generation(
        user_id=None,
        task="translate_en_hi",
        tone="legal",
        title="MRC Explainer",
        source_text="Section 3(6) addresses meritorious reserved category adjustment.",
    )
    assert c_start["status"] == "awaiting_approval"
    assert ca.resume_review(thread_id=c_start["thread_id"], approve=True, reviewer_id=1)["status"] == "completed"

    pa = PetitionAssistantGraph(session_factory=session_cls)
    p_start = pa.start_draft(user_id=None, topic="UPPSC Fairness Memorandum")
    assert p_start["status"] == "awaiting_approval"
    assert p_start["demands_count"] >= 1
    assert pa.resume_review(thread_id=p_start["thread_id"], approve=True, reviewer_id=1)["status"] == "completed"

    pdf_out = build_memorandum_pdf_bytes(
        title="Test Memo",
        addressed_to="UPPSC",
        summary_en="Summary body",
        summary_hi="सारांश",
        demands=[{"title": "Demand 1", "description": "Fair merit migration"}],
        legal_refs=[{"title": "1994 Act", "url": "/know-the-law/"}],
    )
    assert pdf_out.startswith(b"%PDF-")

    # Phase 7: NewsMonitorGraph deduplication + admin publish
    nm = NewsMonitorGraph(session_factory=session_cls)
    upd = [
        {
            "title": "UPPSC Official Notice on PCS 2024 Mains",
            "content": "UPPSC issued an official notification regarding PCS 2024 Mains schedule.",
            "authority": "UPPSC",
            "url": "https://uppsc.up.nic.in/notice-2024",
        }
    ]
    n_start = nm.check_updates(user_id=None, updates=upd)
    assert n_start["status"] == "awaiting_approval"
    n_done = nm.resume_review(thread_id=n_start["thread_id"], approve=True, reviewer_id=1)
    assert n_done["status"] == "completed"
    assert n_done["published_announcement_id"] is not None

    # Duplicate update ignored cleanly
    n_dup = nm.check_updates(user_id=None, updates=upd)
    assert n_dup["status"] == "no_new_updates"
