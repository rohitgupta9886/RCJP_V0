from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict


class OrchestratorState(TypedDict, total=False):
    request_id: str
    thread_id: str
    user_id: Optional[int]
    user_role: str
    requested_module: Optional[str]
    raw_query: str
    sanitized_query: str
    injection_detected: bool
    injection_pattern: str
    language: str  # "en" | "hi" | "mixed"
    intent: str
    target_workflow: str
    response_mode: str  # "direct" | "simple_explanation"
    offer_simple_explanation: bool
    access_granted: bool
    module_enabled: bool
    rejection_reason: str
    status: str  # "completed" | "rejected" | "provider_unconfigured" | "failed"
    response_text: str
    citations: List[Dict[str, Any]]
    requires_human_approval: bool
    provider_used: str
    model_used: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    trace_steps: List[str]
