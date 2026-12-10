# AI API Documentation — RCJP Platform

Base prefix: `/api/v1/ai` (plus UI routes `/ai-assistant/` and `/admin/ai/`).

## Public & Visitor Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/ai/health` | Subsystem enablement, configured provider flags, enabled modules count |
| `GET` | `/api/v1/ai/modules` | Lists all 7 AI workflow configurations |
| `GET` | `/api/v1/ai/search?q=...` | Public hybrid search strictly over verified & indexed legal documents |
| `POST` | `/api/v1/ai/orchestrate` | Central LangGraph router (`query`, optional `thread_id`, `requested_module`) |
| `POST` | `/api/v1/ai/stream` | Server-Sent Events (`text/event-stream`) streaming orchestration |
| `POST` | `/api/v1/ai/recruitment/analyze` | Deterministic Python cutoff & vacancy comparison + anomaly flagging |
| `POST` | `/api/v1/ai/feedback` | Records `1` or `5` user rating (owner-checked when tied to user execution) |

## Authenticated Member Endpoints

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/v1/ai/conversations` | Lists caller's non-archived AI conversation threads |
| `GET` | `/api/v1/ai/conversations/{thread_id}` | Returns messages & citations for owned thread (HTTP `403` cross-user) |
| `POST` | `/api/v1/ai/grievances/draft` | Runs 10-node private `GrievanceAssistantGraph` and stores `AIGrievanceDraft` |
| `GET` | `/api/v1/ai/grievances/drafts` | Lists caller's drafts (or all pending drafts for reviewers/admins) |
| `GET` | `/api/v1/ai/grievances/drafts/{draft_id}` | Reads specific draft (strict owner or reviewer/admin isolation) |

## Staff, Reviewer & Admin Endpoints

| Method | Path | Role Required | Description |
|---|---|---|---|
| `POST` | `/api/v1/ai/knowledge/documents` | Staff | Upload/ingest PDF or text into `awaiting_verification` |
| `POST` | `/api/v1/ai/knowledge/documents/{doc_id}/verify` | Reviewer / Admin | Approve or reject verification |
| `POST` | `/api/v1/ai/knowledge/documents/{doc_id}/index` | Staff | Chunk & embed verified document (`403` if unverified) |
| `POST` | `/api/v1/ai/knowledge/documents/{doc_id}/archive` | Staff | Archive document out of RAG index |
| `POST` | `/api/v1/ai/knowledge/sync-platform` | Admin | Sync published `CourtJudgment`, `GovernmentOrder`, `LegalArticle`, `RecruitmentCase` |
| `POST` | `/api/v1/ai/documents/analyze-text` / `analyze-file` | Staff | Run 15-node `DocumentAnalyzerGraph` with HITL interrupt |
| `POST` | `/api/v1/ai/documents/compare` | Staff | Multi-document legal comparison report |
| `POST` | `/api/v1/ai/reports/{report_id}/review` | Reviewer / Admin | Resume paused LangGraph HITL review (`approve: true/false`) |
| `POST` | `/api/v1/ai/grievances/drafts/{draft_id}/review` | Reviewer / Admin | Finalize or reject paused grievance draft |
| `POST` | `/api/v1/ai/content/generate` | Staff | Bilingual EN/HI translation & tone-controlled editorial draft |
| `POST` | `/api/v1/ai/petitions/memorandum` | Staff | Bilingual memorandum draft from approved demands & verified citations |
| `GET` | `/api/v1/ai/petitions/memorandum/{report_id}/pdf` | Approved=Public / Draft=Staff | Downloadable ReportLab Memorandum PDF |
| `POST` | `/api/v1/ai/news/monitor` | Staff | SSRF-checked update monitor queued for admin approval |
| `PATCH` | `/api/v1/ai/admin/modules/{module_name}` | Admin | Enable/disable module or update provider/tier |
| `GET` | `/api/v1/ai/admin/executions` | Admin | Workflow execution logs & token/cost ledger |
| `GET` | `/api/v1/ai/admin/overview` | Staff | Real-time KPI summary for Admin AI Dashboard |
