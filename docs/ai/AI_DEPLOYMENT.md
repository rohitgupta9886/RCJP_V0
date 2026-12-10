# AI Deployment & Operations Guide — RCJP Platform

## 1. Environment Variables (`.env`)

- `AI_ENABLED=True` — master kill switch for all AI workflows.
- `AI_PRIMARY_PROVIDER=gemini` / `AI_FALLBACK_PROVIDER=openai`
- `GEMINI_API_KEY` or `GOOGLE_API_KEY` / `OPENAI_API_KEY` — supplied via environment secrets (never committed).
- `AI_REQUEST_TIMEOUT_SECONDS=30`, `AI_MAX_RETRIES=2`, `AI_DAILY_BUDGET_USD=10.0`.

## 2. Database & Migration

Run `alembic upgrade head` (`442c1b1fafcb_add_ai_foundation_tables`) before launching Uvicorn/Gunicorn workers. For PostgreSQL production scaling with >50k chunks, add `pgvector` extension alongside `ai_embeddings`.

## 3. Running Locally

```bash
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Visit `/ai-assistant/` (public bilingual assistant) and `/admin/ai/` (staff AI Knowledge Centre & Approvals).
