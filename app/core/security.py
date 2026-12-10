from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections import defaultdict, deque
from enum import Enum
from typing import Dict, Iterable, Optional

import bleach
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.core.config import get_settings


class UserRole(str, Enum):
    PUBLIC_VISITOR = "public_visitor"
    ASPIRANT = "aspirant"
    MEMBER = "member"
    VOLUNTEER_RESEARCHER = "volunteer_researcher"
    LEGAL_REVIEWER = "legal_reviewer"
    DISTRICT_COORDINATOR = "district_coordinator"
    CONTENT_EDITOR = "content_editor"
    MODERATOR = "moderator"
    ADMIN = "admin"
    SUPER_ADMIN = "super_admin"


PRIVILEGED_ROLES = {
    UserRole.LEGAL_REVIEWER.value,
    UserRole.DISTRICT_COORDINATOR.value,
    UserRole.CONTENT_EDITOR.value,
    UserRole.MODERATOR.value,
    UserRole.ADMIN.value,
    UserRole.SUPER_ADMIN.value,
}

ADMIN_ROLES = {UserRole.ADMIN.value, UserRole.SUPER_ADMIN.value}
REVIEWER_ROLES = {
    UserRole.LEGAL_REVIEWER.value,
    UserRole.ADMIN.value,
    UserRole.SUPER_ADMIN.value,
}
EDITOR_ROLES = {
    UserRole.CONTENT_EDITOR.value,
    UserRole.LEGAL_REVIEWER.value,
    UserRole.ADMIN.value,
    UserRole.SUPER_ADMIN.value,
}
MODERATOR_ROLES = {
    UserRole.MODERATOR.value,
    UserRole.ADMIN.value,
    UserRole.SUPER_ADMIN.value,
}

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    if not plain_password or not hashed_password:
        return False
    try:
        return _ph.verify(hashed_password, plain_password)
    except Argon2Error:
        return False


def needs_password_rehash(hashed_password: str) -> bool:
    try:
        return _ph.check_needs_rehash(hashed_password)
    except Argon2Error:
        return False


def _get_serializer(salt: str) -> URLSafeTimedSerializer:
    settings = get_settings()
    return URLSafeTimedSerializer(settings.SECRET_KEY, salt=salt)


def create_session_token(user_id: int, role: str, session_nonce: str) -> str:
    payload = {"uid": user_id, "role": role, "nonce": session_nonce}
    return _get_serializer("rcjp-session").dumps(payload)


def verify_session_token(token: str) -> Optional[Dict]:
    if not token:
        return None
    settings = get_settings()
    try:
        data = _get_serializer("rcjp-session").loads(
            token, max_age=settings.SESSION_MAX_AGE_SECONDS
        )
        if not isinstance(data, dict) or "uid" not in data:
            return None
        return data
    except (BadSignature, SignatureExpired):
        return None


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def verify_csrf_token(cookie_token: Optional[str], submitted_token: Optional[str]) -> bool:
    if not cookie_token or not submitted_token:
        return False
    return hmac.compare_digest(cookie_token.strip(), submitted_token.strip())


def sign_member_code(member_code: str, purpose: str = "verify") -> str:
    """Domain-separated HMAC-SHA256 signature for QR verification vs private card access."""
    settings = get_settings()
    msg = f"{purpose}:{member_code}".encode("utf-8")
    digest = hmac.new(
        settings.CARD_SIGNING_KEY.encode("utf-8"),
        msg,
        hashlib.sha256,
    ).hexdigest()
    return digest[:24]


def verify_member_signature(member_code: str, signature: str, purpose: str = "verify") -> bool:
    if not member_code or not signature:
        return False
    expected = sign_member_code(member_code, purpose=purpose)
    return hmac.compare_digest(expected, signature.strip())


def safe_http_url(url: Optional[str]) -> str:
    """Allow only explicit http/https URLs to block javascript:/data: URI XSS."""
    if not url:
        return "#"
    cleaned = url.strip()
    lowered = cleaned.lower()
    if lowered.startswith("https://") or lowered.startswith("http://"):
        return cleaned
    return "#"


def hash_identifier(value: str) -> str:
    """One-way keyed hash for deduplication (e.g. petition signatures) without storing raw PII."""
    settings = get_settings()
    normalized = value.strip().lower()
    return hmac.new(
        settings.SECRET_KEY.encode("utf-8"),
        normalized.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def sanitize_html(raw_html: str) -> str:
    """Strict HTML sanitization allowing only benign text formatting tags."""
    if not raw_html:
        return ""
    allowed_tags = ["p", "br", "strong", "em", "ul", "ol", "li", "blockquote", "code"]
    return bleach.clean(raw_html, tags=allowed_tags, attributes={}, strip=True)


def sanitize_plain_text(raw_text: str) -> str:
    """Strip all HTML tags for plain-text fields."""
    if not raw_text:
        return ""
    return bleach.clean(raw_text, tags=[], attributes={}, strip=True).strip()


def sanitize_csv_cell(value: object) -> str:
    """Prevent CSV/Spreadsheet formula injection (=, +, -, @, tab, CR)."""
    text = "" if value is None else str(value)
    if text and text[0] in ("=", "+", "-", "@", "\t", "\r"):
        return f"'{text}"
    return text


class SlidingWindowRateLimiter:
    """Thread-safe bounded sliding-window rate limiter with optional reset for tests."""

    def __init__(self, max_keys: int = 10000) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, deque] = defaultdict(deque)
        self._max_keys = max_keys

    def is_allowed(self, key: str, limit: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if len(self._buckets) >= self._max_keys and key not in self._buckets:
                # Evict stale buckets first, or oldest key if full
                stale = [k for k, q in self._buckets.items() if not q or q[-1] <= cutoff]
                for k in stale:
                    del self._buckets[k]
                if len(self._buckets) >= self._max_keys:
                    oldest_key = next(iter(self._buckets))
                    del self._buckets[oldest_key]
            bucket = self._buckets[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                return False
            bucket.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


rate_limiter = SlidingWindowRateLimiter()


def role_in(role: Optional[str], allowed: Iterable[str]) -> bool:
    return bool(role and role in set(allowed))
