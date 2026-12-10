# AI Security & Privacy Architecture — RCJP Platform

## 1. Threat Controls Implemented

- **Prompt Injection & Indirect Document Injection:** `detect_prompt_injection()` blocks override phrases and `<script>` tags on `/orchestrate`, `/stream`, `/grievances/draft`, and `/content/generate`. Uploaded PDFs and retrieved text pass through `neutralize_untrusted_text()` to neutralize directive strings inside untrusted documents.
- **Unverified Knowledge Poisoning Defense:** `KnowledgeCentreService.index_document()` and `retrieve_verified_chunks()` enforce `is_verified == True` and `status == "indexed"` in database queries. Rejected, archived, or unverified uploads cannot influence AI answers.
- **Strict Tenant / User Privacy Isolation:**
  - Private `AIConversation` threads require authenticated ownership (or admin) and validate `session_key` on anonymous threads.
  - Private `AIGrievanceDraft` records are readable only by their owning candidate or authorized `REVIEWER_ROLES | ADMIN_ROLES`, and never indexed into the public RAG store.
- **SSRF Defense:** `validate_safe_external_url()` rejects non-HTTP(S) schemes (`file://`, `javascript:`), loopback hosts (`localhost`, `127.0.0.1`, `::1`), and RFC1918/link-local IPs (`169.254.169.254`, `10.*`, `192.168.*`) in both Knowledge Centre URLs and `NewsMonitorGraph`.
- **Upload Security:** All uploaded PDFs/images use `save_validated_upload()` (UUID storage filenames, traversal prevention, 5 MB limit, magic-byte signature verification).
- **Human-in-the-Loop Publication Gate:** `DocumentAnalyzerGraph`, `GrievanceAssistantGraph`, `ContentAssistantGraph`, `PetitionAssistantGraph`, and `NewsMonitorGraph` all pause via LangGraph `interrupt()` (`AIApproval`) before publishing any report, grievance draft, memorandum, or announcement.
- **PII Redaction & Secret Protection:** `scrub_pii()` redacts emails, 10-digit phone numbers, and Gemini/OpenAI API keys before writing `ai_workflow_executions` or logs. API keys are read strictly from environment settings and never embedded in code or responses.
