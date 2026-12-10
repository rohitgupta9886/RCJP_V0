from datetime import datetime, timezone

from app.services.membership_card import (
    build_verification_payload,
    generate_membership_card_pdf,
    generate_qr_png_bytes,
)


def test_qr_and_pdf_generation():
    url = build_verification_payload("RCJP-UP-2026-00001", base_url="https://rcjp.org.in")
    assert "RCJP-UP-2026-00001" in url
    assert "sig=" in url

    qr_bytes = generate_qr_png_bytes(url)
    assert qr_bytes.startswith(b"\x89PNG")

    pdf_bytes = generate_membership_card_pdf(
        member_code="RCJP-UP-2026-00001",
        full_name="Asha Verma",
        district="Prayagraj",
        category_interest="OBC",
        membership_tier="Member",
        status="verified",
        issued_at=datetime.now(timezone.utc),
        verify_url=url,
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1500
