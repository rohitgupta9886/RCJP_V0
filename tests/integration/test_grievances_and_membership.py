import re
from urllib.parse import parse_qs, urlparse

from app.core.security import UserRole
from tests.conftest import create_user_and_login, get_csrf_token


def test_grievance_submission_tracking_document_and_verification(client, db_session):
    csrf = get_csrf_token(client, "/report-case/")
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n%%EOF"
    resp = client.post(
        "/report-case/",
        data={
            "csrf_token": csrf,
            "reporter_name": "Sunita Yadav",
            "reporter_email": "sunita@example.org",
            "district": "Lucknow",
            "exam_name": "UPPSC PCS 2024",
            "advertisement_no": "A-1/E-1/2024",
            "recruitment_stage": "Preliminary",
            "category": "OBC",
            "description": "Scored above open cutoff in preliminary stage without age relaxation; seeking clarity on list allocation.",
        },
        files={"supporting_doc": ("scorecard.pdf", pdf_bytes, "application/pdf")},
        follow_redirects=False,
    )
    assert resp.status_code == 303
    loc = resp.headers["location"]
    parsed = parse_qs(urlparse(loc).query)
    code = parsed["code"][0]
    token = parsed["token"][0]
    assert code.startswith("GRV-2026-")

    # Track with valid code & token
    track_resp = client.get(f"/report-case/track?code={code}&token={token}")
    assert track_resp.status_code == 200
    assert "UPPSC PCS 2024" in track_resp.text

    # Download supporting document with valid token
    doc_resp = client.get(f"/report-case/{code}/document?token={token}")
    assert doc_resp.status_code == 200
    assert doc_resp.content.startswith(b"%PDF-")

    # Legal reviewer verifies grievance -> dashboard verified_grievances increments
    create_user_and_login(
        client, db_session, email="reviewer@rcjp.org.in", role=UserRole.LEGAL_REVIEWER.value
    )
    admin_page = client.get("/admin/")
    assert admin_page.status_code == 200
    m = re.search(r'action="/admin/grievances/(\d+)/review"', admin_page.text)
    assert m
    gid = m.group(1)

    csrf_rev = get_csrf_token(client, "/admin/")
    rev_resp = client.post(
        f"/admin/grievances/{gid}/review",
        data={
            "csrf_token": csrf_rev,
            "status": "verified",
            "reviewer_notes": "Verified scorecard and advertisement details.",
            "is_public_anonymized": "true",
        },
        follow_redirects=False,
    )
    assert rev_resp.status_code == 303

    stats = client.get("/api/v1/stats").json()
    assert stats["verified_grievances"] == 1


def test_membership_registration_digital_card_pdf_and_qr_verify(client):
    csrf = get_csrf_token(client, "/membership/")
    resp = client.post(
        "/membership/",
        data={
            "csrf_token": csrf,
            "full_name": "Dr. Amitabh Gautam",
            "email": "amitabh@example.org",
            "phone": "9876543210",
            "district": "Varanasi",
            "category_interest": "SC",
            "membership_tier": "Member",
            "legal_disclaimer_accepted": "true",
        },
        follow_redirects=False,
    )
    assert resp.status_code == 303
    card_url = resp.headers["location"]
    assert "/membership/card/RCJP-UP-2026-" in card_url

    card_page = client.get(card_url)
    assert card_page.status_code == 200
    assert "Dr. Amitabh Gautam" in card_page.text
    assert "data:image/png;base64," in card_page.text

    parsed = urlparse(card_url)
    member_code = parsed.path.split("/")[-1]
    card_sig = parse_qs(parsed.query)["sig"][0]

    pdf_resp = client.get(f"/membership/card/{member_code}/pdf?sig={card_sig}")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content.startswith(b"%PDF-")

    # Extract QR verification link from card page (uses domain-separated verify sig)
    import re as _re
    m_ver = _re.search(r'href="(/membership/verify/[^"]+)"', card_page.text)
    assert m_ver
    verify_resp = client.get(m_ver.group(1))
    assert verify_resp.status_code == 200
    assert "सत्यापित डिजिटल सदस्यता आईडी" in verify_resp.text
    verify_en = client.get(f"{m_ver.group(1)}&lang=en")
    assert verify_en.status_code == 200
    assert "Verified Digital Membership ID" in verify_en.text
