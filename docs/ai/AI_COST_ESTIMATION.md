# AI Cost Estimation & Optimization — RCJP Platform

## 1. Tiered Model Routing (`app/ai/providers.py`)

- **Chat & Simple Classification Tier (`tier="chat"`):** Routes to economical models (`gemini-2.5-flash` at `$0.00015`/`$0.00060` per 1K input/output tokens, or `gpt-4o-mini` fallback).
- **Complex Legal & Multi-Document Tier (`tier="complex"`):** Routes to reasoning models (`gemini-2.5-pro` at `$0.00125`/`$0.00500` per 1K tokens, or `gpt-4o` fallback) strictly for Document Analysis, Document Comparison, and Memorandum Drafting.
- **Deterministic Non-LLM Workloads ($0 LLM Cost):** `RecruitmentAnalyzerGraph` numerical cutoff calculations, PDF extraction, regex provision extraction, and `local_lexical` fallback embeddings execute purely in Python with zero external API token spend.

## 2. Expenditure Controls

- Token counts (`prompt_tokens`, `completion_tokens`) and `estimated_cost_usd` are logged per call in `ai_usage_logs` and `ai_workflow_executions`.
- Sliding-window per-user/IP rate limits guard `/orchestrate` (30/min), `/stream` (20/min), `/recruitment/analyze` (20/min), and `/grievances/draft` (15/min).
- Admins can disable expensive modules individually at runtime via `PATCH /api/v1/ai/admin/modules/{module_name}` or `/admin/ai/`.
