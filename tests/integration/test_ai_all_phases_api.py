from __future__ import annotations

import io
from reportlab.pdfgen import canvas

from app.core.security import UserRole
from app.models import Announcement, Memorandum
from tests.conftest import create_user_and_login


def _pdf_bytes(text: str) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(48, 750, text)
    c.save()
    return buf.getvalue()


def test_ai_web_ui_and_verified_search_and_recruitment_api(test_env):
    client, session_cls, _u = test_env

    # Public AI Assistant UI loads in Hindi by default and switches cleanly to English
    res_hi = client.get("/ai-assistant/")
    assert res_hi.status_code == 200
    assert "AI विधिक एवं आरक्षण माइग्रेशन सहायक" in res_hi.text
    assert "ai-simple-prompt" in res_hi.text
    assert "ai-yes-simple-btn" in res_hi.text
    assert "ai-no-simple-btn" in res_hi.text
    assert "ai-simple-box" in res_hi.text

    res_en = client.get("/ai-assistant/?lang=en")
    assert res_en.status_code == 200
    assert "AI Legal" in res_en.text
    assert "ai-stream-btn" in res_en.text
    assert "ai-recruit-chart" in res_en.text

    # Public verified RAG search works against platform-synced corpus
    search = client.get("/api/v1/ai/search", params={"q": "9 January 2020 Office Memorandum"})
    assert search.status_code == 200
    data = search.json()
    assert data["count"] >= 1
    assert any("2020" in r["title"] or "2020" in r["content"] for r in data["results"])

    # Public deterministic recruitment analyzer API
    rec = client.post(
        "/api/v1/ai/recruitment/analyze",
        json={
            "exam_name": "UPPSC PCS 2024",
            "stage": "preliminary",
            "rows": [
                {"category": "General", "cutoff": 115.0, "vacancies": 150},
                {"category": "OBC", "cutoff": 122.0, "vacancies": 80},
            ],
        },
    )
    assert rec.status_code == 200
    rdata = rec.json()
    assert rdata["statistics"]["open_cutoff"] == 115.0
    assert rdata["statistics"]["per_category"]["OBC"]["diff_vs_open"] == 7.0
    assert len(rdata["anomalies"]["potential_inconsistencies"]) == 1

    # Admin AI dashboard denied to non-staff
    assert client.get("/admin/ai/").status_code == 401

    db = session_cls()
    try:
        create_user_and_login(client, db, email="admin.ui@rcjp.org", role=UserRole.ADMIN.value)
    finally:
        db.close()

    admin_ui = client.get("/admin/ai/")
    assert admin_ui.status_code == 200
    assert "AI Knowledge Centre" in admin_ui.text
    assert "kc-upload-form" in admin_ui.text
    assert "doc-compare-form" in admin_ui.text
    assert "content-gen-form" in admin_ui.text
    assert "petition-memo-form" in admin_ui.text
    assert "news-mon-form" in admin_ui.text
    assert "AI Knowledge Centre" in admin_ui.text


def test_knowledge_centre_lifecycle_doc_compare_content_petition_and_news_e2e(test_env):
    client, session_cls, _u = test_env
    db = session_cls()
    try:
        create_user_and_login(client, db, email="admin.flow@rcjp.org", role=UserRole.ADMIN.value)
    finally:
        db.close()

    # 1. Upload a PDF judgment -> awaits verification -> verify -> index -> archive
    pdf = _pdf_bytes("Allahabad High Court Single Judge Writ-A 2024 on UPPSC PCS reservation migration rule.")
    up = client.post(
        "/api/v1/ai/knowledge/documents",
        data={
            "title": "Sample HC Ruling 2024",
            "document_type": "court_judgment",
            "issuing_authority": "Allahabad High Court",
            "case_number": "Writ-A No. 12345 of 2024",
            "legal_nature": "single_judge_under_appeal",
        },
        files={"file": ("hc_2024.pdf", pdf, "application/pdf")},
    )
    assert up.status_code == 200
    doc_id = up.json()["document_id"]
    assert up.json()["status"] == "awaiting_verification"

    # Indexing unverified document fails 403
    assert client.post(f"/api/v1/ai/knowledge/documents/{doc_id}/index").status_code == 403

    # Verify then index
    assert (
        client.post(
            f"/api/v1/ai/knowledge/documents/{doc_id}/verify",
            json={"approve": True, "notes": "Authentic writ order"},
        ).status_code
        == 200
    )
    idx = client.post(f"/api/v1/ai/knowledge/documents/{doc_id}/index")
    assert idx.status_code == 200
    assert idx.json()["chunks_indexed"] >= 1

    # Search finds newly verified chunk, then vanishes after archiving
    assert client.get("/api/v1/ai/search", params={"q": "12345"}).json()["count"] >= 1
    assert client.post(f"/api/v1/ai/knowledge/documents/{doc_id}/archive").status_code == 200
    assert client.get("/api/v1/ai/search", params={"q": "12345"}).json()["count"] == 0

    # 2. Multi-document comparison API
    all_docs = client.get("/api/v1/ai/knowledge/documents").json()
    doc_ids = [d["id"] for d in all_docs[:2]]
    cmp_res = client.post(
        "/api/v1/ai/documents/compare",
        json={"document_ids": doc_ids, "question": "Does the 2020 GO override judicial rules?"},
    )
    assert cmp_res.status_code == 200
    assert "Legal Hierarchy Rule" in cmp_res.json()["legal_hierarchy_note"]

    # 3. Document Analyzer file upload + human approval
    ana = client.post(
        "/api/v1/ai/documents/analyze-file",
        files={"file": ("go_analysis.pdf", pdf, "application/pdf")},
    )
    assert ana.status_code == 200
    ana_report_id = ana.json()["report_id"]
    assert ana.json()["status"] == "awaiting_approval"
    rev = client.post(
        f"/api/v1/ai/reports/{ana_report_id}/review",
        json={"approve": True, "notes": "Approved for reference"},
    )
    assert rev.status_code == 200
    assert rev.json()["status"] == "completed"

    # 4. Content generation + Petition memorandum + PDF download + approval
    cnt = client.post(
        "/api/v1/ai/content/generate",
        json={
            "task": "simplify_legal",
            "tone": "educational",
            "title": "Simple MRC Guide",
            "source_text": "Open vacancies are competed by all eligible candidates on merit.",
        },
    )
    assert cnt.status_code == 200
    assert cnt.json()["status"] == "awaiting_approval"

    pet = client.post(
        "/api/v1/ai/petitions/memorandum",
        json={"topic": "UPPSC Transparency Representation 2026", "addressed_to": "UPPSC Prayagraj"},
    )
    assert pet.status_code == 200
    pet_report_id = pet.json()["report_id"]
    assert (
        client.post(
            f"/api/v1/ai/reports/{pet_report_id}/review",
            json={"approve": True, "notes": "Approve memorandum"},
        ).status_code
        == 200
    )
    pdf_dl = client.get(f"/api/v1/ai/petitions/memorandum/{pet_report_id}/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.headers["content-type"] == "application/pdf"
    assert pdf_dl.content.startswith(b"%PDF-")

    # 5. News monitor -> pending -> admin approval publishes Announcement
    nm = client.post(
        "/api/v1/ai/news/monitor",
        json={
            "updates": [
                {
                    "title": "High Court Lists UPPSC Special Appeal",
                    "content": "Allahabad High Court listed the UPPSC reservation migration special appeal for hearing.",
                    "authority": "Allahabad High Court",
                    "url": "https://www.allahabadhighcourt.in/appeal-list",
                }
            ]
        },
    )
    assert nm.status_code == 200
    nm_rep_id = nm.json()["report_id"]
    nm_rev = client.post(
        f"/api/v1/ai/reports/{nm_rep_id}/review",
        json={"approve": True, "notes": "Verified cause list entry"},
    )
    assert nm_rev.status_code == 200
    assert nm_rev.json()["published_announcement_id"] is not None

    # Overview stats endpoint works
    ov = client.get("/api/v1/ai/admin/overview")
    assert ov.status_code == 200
    assert ov.json()["ai_reports"] >= 3

    db = session_cls()
    try:
        assert db.query(Memorandum).count() >= 1
        assert db.query(Announcement).filter(Announcement.title_en.ilike("%Special Appeal%")).count() == 1
    finally:
        db.close()
