# AI Database Design — RCJP Platform

**Schema Migration:** `alembic/versions/442c1b1fafcb_add_ai_foundation_tables.py` (`2e5e6a3e4aca -> 442c1b1fafcb`)  
**ORM Definitions:** `app/models/ai.py` (17 tables exported via `app/models/__init__.py`)

---

## 1. Entity Relationship Overview

```mermaid
erDiagram
    users ||--o{ ai_conversations : owns
    ai_conversations ||--o{ ai_messages : contains
    users ||--o{ ai_workflow_executions : triggers
    ai_documents ||--o{ ai_document_versions : versions
    ai_document_versions ||--o{ ai_document_chunks : splits
    ai_document_chunks ||--o| ai_embeddings : embeds
    ai_documents ||--o{ ai_analysis_reports : summarizes
    grievances ||--o{ ai_grievance_drafts : assists
```

## 2. Tables Added in Phase 1 Migration

| Table | Purpose |
|---|---|
| `ai_conversations` | Stores `thread_id`, optional `user_id`, `session_key`, language, active module, archive flag |
| `ai_messages` | Stores ordered `user`/`assistant`/`system` messages, `intent`, `citations`, and `metadata_json` |
| `ai_workflow_executions` | Tracks `execution_id`, latency, status, provider/model used, token counts, USD cost estimate, and `trace_steps` |
| `ai_checkpoints` | LangGraph serialized checkpoint snapshots keyed uniquely by `(thread_id, checkpoint_ns, checkpoint_id)` |
| `ai_checkpoint_writes` | LangGraph pending intermediate writes keyed uniquely by `(thread_id, checkpoint_ns, checkpoint_id, task_id, idx)` |
| `ai_sources` | Registry of permitted official portals (seeded: UPPSC, Allahabad High Court, Supreme Court of India) |
| `ai_documents` | Master metadata for judgments, GOs, notifications, verification status, and legal nature |
| `ai_document_versions` | Versioned storage paths, SHA-256 hashes, extracted text, page count, and OCR flag |
| `ai_document_chunks` | Page/paragraph-referenced text chunks linked to `ai_document_versions` |
| `ai_embeddings` | Vector payload JSON + provider/model/dimensions linked 1:1 to `ai_document_chunks` |
| `ai_retrieval_logs` | Logs queries, retrieved chunk IDs, and top retrieval score per execution |
| `ai_analysis_reports` | Pending-review Hindi/English AI reports linked to `ai_documents` |
| `ai_grievance_drafts` | Structured candidate grievance drafts and missing-information checklists |
| `ai_approvals` | Human-in-the-loop review decisions (`target_type`, `target_id`, `status`, `reviewer_id`) |
| `ai_usage_logs` | Token and cost ledger indexed by `execution_id` and `provider` |
| `ai_model_configurations` | Admin-toggleable config per workflow module (`is_enabled`, `primary_provider`, `model_tier`, `requires_human_approval`) |
| `ai_feedback` | User thumbs-down (`1`) / thumbs-up (`5`) feedback linked to `execution_id` |
