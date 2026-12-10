import pytest

from app.core.config import Settings
from app.core.security import (
    SlidingWindowRateLimiter,
    create_session_token,
    hash_password,
    sanitize_csv_cell,
    sanitize_html,
    sanitize_plain_text,
    sign_member_code,
    verify_csrf_token,
    verify_member_signature,
    verify_password,
    verify_session_token,
)


def test_argon2_password_hashing():
    pw = "ConstitutionalMerit!2026"
    hashed = hash_password(pw)
    assert hashed != pw
    assert verify_password(pw, hashed) is True
    assert verify_password("wrong", hashed) is False
    assert verify_password("", hashed) is False


def test_session_token_roundtrip_and_tamper_rejection():
    token = create_session_token(42, "admin", "nonce-123")
    payload = verify_session_token(token)
    assert payload is not None
    assert payload["uid"] == 42
    assert payload["role"] == "admin"
    assert verify_session_token(token + "tamper") is None


def test_csrf_and_member_signature_hmac():
    assert verify_csrf_token("abc123", "abc123") is True
    assert verify_csrf_token("abc123", "xyz") is False
    sig = sign_member_code("RCJP-UP-2026-00001")
    assert verify_member_signature("RCJP-UP-2026-00001", sig) is True
    assert verify_member_signature("RCJP-UP-2026-00002", sig) is False


def test_xss_and_csv_injection_sanitization():
    dirty = '<script>alert(1)</script><p onclick="evil()">Hello</p>'
    assert "<script>" not in sanitize_html(dirty)
    assert "onclick" not in sanitize_html(dirty)
    assert sanitize_plain_text('<img src=x onerror=alert(1)>Safe') == "Safe"

    assert sanitize_csv_cell("=CMD|'/C calc'!A0").startswith("'")
    assert sanitize_csv_cell("+1+1").startswith("'")
    assert sanitize_csv_cell("-2+3").startswith("'")
    assert sanitize_csv_cell("@SUM(A1:A2)").startswith("'")
    assert sanitize_csv_cell("Normal Value") == "Normal Value"


def test_rate_limiter():
    rl = SlidingWindowRateLimiter()
    assert rl.is_allowed("k", limit=2, window_seconds=60) is True
    assert rl.is_allowed("k", limit=2, window_seconds=60) is True
    assert rl.is_allowed("k", limit=2, window_seconds=60) is False


def test_production_safety_rejects_weak_secrets():
    s = Settings(APP_ENV="production", APP_DEBUG=False, SECRET_KEY="secret", CARD_SIGNING_KEY="secret")
    with pytest.raises(ValueError):
        s.assert_production_safety()
