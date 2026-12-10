from __future__ import annotations

import logging
from typing import Optional

from app.core.config import get_settings

logger = logging.getLogger("rcjp.tasks")
settings = get_settings()

try:
    from celery import Celery

    celery_app = Celery(
        "rcjp",
        broker=settings.CELERY_BROKER_URL,
        backend=settings.CELERY_RESULT_BACKEND,
    )
    celery_app.conf.update(
        task_always_eager=settings.CELERY_TASK_ALWAYS_EAGER,
        task_serializer="json",
        accept_content=["json"],
        result_serializer="json",
        timezone="Asia/Kolkata",
    )
    CELERY_AVAILABLE = True
except ImportError:
    celery_app = None
    CELERY_AVAILABLE = False


def _task_decorator(fn):
    if celery_app is not None:
        return celery_app.task(name=f"rcjp.{fn.__name__}")(fn)
    return fn


@_task_decorator
def dispatch_notification_broadcast(broadcast_id: int, target_role: str, title: str) -> dict:
    """Background task to record & dispatch institutional notification broadcasts."""
    logger.info("Dispatched broadcast_id=%s target_role=%s title=%s", broadcast_id, target_role, title)
    return {"broadcast_id": broadcast_id, "target_role": target_role, "status": "dispatched"}


@_task_decorator
def log_grievance_submission_task(tracking_code: str, exam_name: str) -> dict:
    """Background task for post-submission grievance acknowledgement & audit logging."""
    logger.info("Grievance queued for legal review: code=%s exam=%s", tracking_code, exam_name)
    return {"tracking_code": tracking_code, "status": "queued"}


def enqueue_task(task_fn, *args, **kwargs) -> Optional[object]:
    """Dispatch via Celery when broker is active; fall back cleanly to synchronous call in eager/local mode."""
    if celery_app is not None and not settings.CELERY_TASK_ALWAYS_EAGER:
        try:
            return task_fn.delay(*args, **kwargs)
        except Exception as exc:
            logger.warning("Celery broker unavailable, falling back to eager execution: %s", exc)
    return task_fn(*args, **kwargs)
