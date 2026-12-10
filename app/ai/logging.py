from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from app.models.ai import AIUsageLog, AIWorkflowExecution

logger = logging.getLogger("rcjp.ai")
if not logger.handlers:
    handler = logging.StreamHandler()
    formatter = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\b(?:\+?\d{1,3}[- ]?)?\d{10}\b")
_KEY_RE = re.compile(r"(AIza[0-9A-Za-z\-_]{20,}|sk-[A-Za-z0-9\-_]{20,}|AQ\.[A-Za-z0-9\-_]{20,})")


def scrub_pii(text: str) -> str:
    """Redact emails, phone numbers, and API keys before logging or telemetry persistence."""
    if not text:
        return ""
    cleaned = _KEY_RE.sub("[REDACTED_KEY]", text)
    cleaned = _EMAIL_RE.sub("[REDACTED_EMAIL]", cleaned)
    cleaned = _PHONE_RE.sub("[REDACTED_PHONE]", cleaned)
    return cleaned


def log_ai_event(event: str, **fields: Any) -> None:
    safe_fields = {k: scrub_pii(str(v)) if isinstance(v, str) else v for k, v in fields.items()}
    logger.info("event=%s details=%s", event, safe_fields)


def persist_workflow_execution(
    db: Session,
    *,
    execution_id: str,
    thread_id: str,
    workflow_name: str,
    user_id: int | None,
    status: str,
    input_summary: str,
    output_summary: str,
    error_message: str = "",
    latency_ms: int = 0,
    provider_used: str = "",
    model_used: str = "",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
    trace_steps: List[str] | None = None,
) -> AIWorkflowExecution:
    record = AIWorkflowExecution(
        execution_id=execution_id,
        thread_id=thread_id,
        workflow_name=workflow_name,
        user_id=user_id,
        status=status,
        input_summary=scrub_pii(input_summary)[:500],
        output_summary=scrub_pii(output_summary)[:500],
        error_message=scrub_pii(error_message)[:2000],
        latency_ms=max(0, latency_ms),
        provider_used=provider_used,
        model_used=model_used,
        prompt_tokens=max(0, prompt_tokens),
        completion_tokens=max(0, completion_tokens),
        estimated_cost_usd=max(0.0, estimated_cost_usd),
        trace_steps=trace_steps or [],
        completed_at=datetime.now(timezone.utc) if status in {"completed", "failed", "awaiting_approval"} else None,
    )
    db.add(record)
    if prompt_tokens > 0 or completion_tokens > 0:
        db.add(
            AIUsageLog(
                execution_id=execution_id,
                provider=provider_used or "none",
                model_name=model_used or "none",
                task_tier="orchestrator",
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                estimated_cost_usd=estimated_cost_usd,
            )
        )
    db.commit()
    db.refresh(record)
    return record
