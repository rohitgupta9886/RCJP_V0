# AI Testing Strategy & Verification — RCJP Platform

## Test Suites

- `tests/unit/test_ai_foundation.py`: Unit tests for guardrails, EN/HI/mixed language detection, PII scrubbing, provider fallback & unconfigured refusal, and `SQLAlchemyCheckpointSaver` persistence.
- `tests/unit/test_ai_workflows.py`: Unit & integration tests covering PDF text extraction, scanned PDF detection, unverified-document exclusion, `LegalAssistantGraph` bilingual citations & missing-evidence refusal, `DocumentAnalyzerGraph` HITL interrupt/resume & multi-doc comparison, deterministic `RecruitmentAnalyzerGraph` math & anomaly flagging, `GrievanceAssistantGraph` draft generation & completeness scoring, `ContentAssistantGraph`, `PetitionAssistantGraph` ReportLab PDF export, and `NewsMonitorGraph` deduplication + admin approval announcement publication.
- `tests/integration/test_ai_orchestrator_api.py`: End-to-end API, SSE streaming, UI routes (`/ai-assistant/`, `/admin/ai/`), and module toggle tests.
- `tests/security/test_ai_pentest.py`: Adversarial penetration suite testing indirect prompt injection inside uploaded PDFs, cross-user IDOR on conversations and grievance drafts, unverified RAG poisoning attempts, SSRF payloads (`http://169.254.169.254`, `http://127.0.0.1`, `file://`), magic-byte upload spoofing, RBAC privilege escalation, unapproved memorandum PDF blocking, and sliding-window rate limits.
