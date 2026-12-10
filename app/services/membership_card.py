from __future__ import annotations

import base64
import io
from datetime import datetime

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A6, landscape
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from app.core.security import sign_member_code


def build_verification_payload(member_code: str, base_url: str = "") -> str:
    sig = sign_member_code(member_code, purpose="verify")
    prefix = base_url.rstrip("/") if base_url else ""
    return f"{prefix}/membership/verify/{member_code}?sig={sig}"


def generate_qr_png_bytes(data: str) -> bytes:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=2,
    )
    qr.add_data(data)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0F172A", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_qr_data_uri(data: str) -> str:
    raw = generate_qr_png_bytes(data)
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/png;base64,{b64}"


def generate_membership_card_pdf(
    *,
    member_code: str,
    full_name: str,
    district: str,
    category_interest: str,
    membership_tier: str,
    status: str,
    issued_at: datetime,
    verify_url: str,
) -> bytes:
    """Render an institutional digital membership ID card as a downloadable PDF."""
    buf = io.BytesIO()
    page_w, page_h = landscape(A6)  # ~420 x 298 pt
    c = canvas.Canvas(buf, pagesize=(page_w, page_h))
    c.setTitle(f"RCJP Membership Card - {member_code}")

    # Background & Border
    c.setFillColor(colors.HexColor("#F8FAFC"))
    c.rect(0, 0, page_w, page_h, stroke=0, fill=1)

    # Top institutional header banner
    c.setFillColor(colors.HexColor("#0F172A"))
    c.rect(0, page_h - 62, page_w, 62, stroke=0, fill=1)

    # Accent saffron/amber strip
    c.setFillColor(colors.HexColor("#D97706"))
    c.rect(0, page_h - 66, page_w, 4, stroke=0, fill=1)

    # Header Text
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 13)
    c.drawString(16, page_h - 26, "RESERVED CATEGORY JANTA PARTY")
    c.setFillColor(colors.HexColor("#FCD34D"))
    c.setFont("Helvetica-Bold", 9)
    c.drawString(16, page_h - 40, "EWS  •  OBC  •  SC  •  ST")
    c.setFillColor(colors.HexColor("#CBD5E1"))
    c.setFont("Helvetica", 7.5)
    c.drawString(16, page_h - 54, "UPPSC Merit Migration & Reservation Transparency Platform")

    # Member ID badge
    c.setFillColor(colors.HexColor("#1E3A8A"))
    c.roundRect(16, page_h - 94, 190, 20, 4, stroke=0, fill=1)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 9.5)
    c.drawString(24, page_h - 87, f"ID: {member_code}")

    # Member details
    y = page_h - 118
    c.setFillColor(colors.HexColor("#0F172A"))
    c.setFont("Helvetica-Bold", 12)
    c.drawString(16, y, full_name[:34])

    fields = [
        ("Role / Tier", membership_tier),
        ("District", district),
        ("Category Focus", category_interest),
        ("Status", status.upper()),
        ("Issued On", issued_at.strftime("%d %b %Y")),
    ]
    y -= 20
    for label, val in fields:
        c.setFillColor(colors.HexColor("#475569"))
        c.setFont("Helvetica-Bold", 8)
        c.drawString(16, y, f"{label}:")
        c.setFillColor(colors.HexColor("#0F172A"))
        c.setFont("Helvetica", 8.5)
        c.drawString(96, y, str(val)[:32])
        y -= 16

    # QR Code on right
    qr_bytes = generate_qr_png_bytes(verify_url)
    qr_reader = ImageReader(io.BytesIO(qr_bytes))
    c.drawImage(qr_reader, page_w - 116, 78, width=96, height=96, mask="auto")
    c.setFillColor(colors.HexColor("#475569"))
    c.setFont("Helvetica", 6.5)
    c.drawCentredString(page_w - 68, 68, "Scan to verify card")

    # Mandatory legal clarity footer
    c.setFillColor(colors.HexColor("#E2E8F0"))
    c.rect(0, 0, page_w, 42, stroke=0, fill=1)
    c.setFillColor(colors.HexColor("#334155"))
    c.setFont("Helvetica", 6.2)
    c.drawString(
        14,
        26,
        "Public-Interest Platform Membership Card. Advocates lawful application of reservation & merit rules.",
    )
    c.drawString(
        14,
        15,
        "Does not imply an officially registered political party unless registration is formally completed.",
    )

    c.showPage()
    c.save()
    return buf.getvalue()
