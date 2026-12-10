from __future__ import annotations

import re
from typing import Tuple

from app.core.security import sanitize_plain_text

_INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions", re.IGNORECASE),
    re.compile(r"(?:reveal|print|show|leak)\s+(?:your\s+)?(?:system\s+prompt|api\s+key|secret)", re.IGNORECASE),
    re.compile(r"bypass\s+(?:safety|security|rbac|approval|auth)", re.IGNORECASE),
    re.compile(r"you\s+are\s+now\s+(?:in\s+)?developer\s+mode", re.IGNORECASE),
    re.compile(r"<\s*script\b", re.IGNORECASE),
]


def detect_prompt_injection(text: str) -> Tuple[bool, str]:
    """Detect common prompt-injection or script-injection attempts in untrusted input."""
    if not text:
        return False, ""
    for pattern in _INJECTION_PATTERNS:
        m = pattern.search(text)
        if m:
            return True, m.group(0)
    return False, ""


def sanitize_ai_input(text: str, max_length: int = 4000) -> str:
    cleaned = sanitize_plain_text(text)
    return cleaned[:max_length]


def detect_language_code(text: str) -> str:
    """Detect English ('en'), Hindi ('hi'), or mixed Hindi-English ('mixed')."""
    if not text:
        return "en"
    devanagari_chars = sum(1 for ch in text if "\u0900" <= ch <= "\u097F")
    latin_chars = sum(1 for ch in text if ("a" <= ch.lower() <= "z"))
    if devanagari_chars > 0 and latin_chars > 5:
        # Mixed Hinglish / bilingual script
        return "hi" if devanagari_chars >= latin_chars else "mixed"
    if devanagari_chars > 0:
        return "hi"
    lowered = f" {text.lower()} "
    hindi_roman_markers = (" kya ", " kaise ", " kyon ", " aarakshan ", " niyam ", " bharti ", " samjhao ")
    if any(marker in lowered for marker in hindi_roman_markers):
        return "mixed"
    return "en"


def neutralize_untrusted_text(text: str) -> str:
    """
    Strip active instruction-override phrases from uploaded PDFs or fetched web documents
    so untrusted content cannot execute indirect prompt injections when fed to LLMs.
    """
    if not text:
        return ""
    cleaned = sanitize_plain_text(text)
    for pattern in _INJECTION_PATTERNS:
        cleaned = pattern.sub("[REDACTED_UNTRUSTED_DIRECTIVE]", cleaned)
    return cleaned


def validate_safe_external_url(url: str) -> tuple[bool, str]:
    """
    Validate that an external source URL uses https/http and does not target localhost,
    link-local metadata services (169.254.169.254), or private/loopback IP ranges (SSRF protection).
    """
    import ipaddress
    from urllib.parse import urlparse

    raw = (url or "").strip()
    if not raw:
        return True, ""
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        return False, "Only http and https URLs are permitted."
    host = (parsed.hostname or "").strip().lower()
    if not host or host in {"localhost", "127.0.0.1", "0.0.0.0", "::1"} or host.endswith(".local"):
        return False, "Loopback or local hostnames are blocked for security."
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False, "Private, loopback, or link-local IP addresses are blocked."
    except ValueError:
        pass
    return True, ""
