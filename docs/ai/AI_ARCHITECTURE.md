# AI Architecture — Reserved Category Janta Party (RCJP)

**Platform:** UPPSC Merit Migration & Reservation Transparency Platform  
**Organization:** Reserved Category Janta Party (`EWS • OBC • SC • ST`)  
**Backend:** FastAPI + SQLAlchemy 2.0 + Alembic + Jinja2  
**Orchestration Framework:** LangGraph (`langgraph`)

## System Architecture Diagram

```mermaid
flowchart TD
    Visitor["Visitor / Member UI (/ai-assistant/)"] --> Router["FastAPI AI Router (/api/v1/ai/*)"]
    Admin["Admin / Reviewer UI (/admin/ai/)"] --> Router
    Router --> Guard["Guardrails & RBAC (guardrails.py)"]
    Guard --> Orch["Central AIOrchestrator (orchestrator.py)"]
    Orch --> W1["LegalAssistantGraph (RAG)"]
    Orch --> W2["DocumentAnalyzerGraph (OCR + HITL)"]
    Orch --> W3["RecruitmentAnalyzerGraph (Deterministic)"]
    Orch --> W4["GrievanceAssistantGraph (Private HITL)"]
    Orch --> W5["Content & Petition Graphs (Bilingual PDF)"]
    Orch --> W6["NewsMonitorGraph (Permitted Sources)"]
    W1 --> RAG["KnowledgeCentreService & Retrieval"]
    Orch --> CP["SQLAlchemyCheckpointSaver (ai_checkpoints)"]
    Orch --> Prov["ModelProviderService (Gemini / OpenAI)"]
    Orch --> Obs["PII-Scrubbed Telemetry (ai_workflow_executions, ai_usage_logs)"]
```

## Implemented Layers (Phases 1–8 Complete)

- **API & Web UI:** `app/routers/ai.py`, `app/routers/ai_web.py`, `templates/ai/assistant.html`, `templates/admin/ai_dashboard.html`.
- **Orchestration & Persistence:** `app/ai/orchestrator.py`, `app/ai/checkpointer.py`, `app/ai/state.py`.
- **Modular Workflows:** `app/ai/workflows/*.py` (all 7 specialized LangGraph workflows).
- **RAG & Ingestion:** `app/ai/rag/ingestion.py`, `app/ai/rag/retrieval.py`.
- **Security, Providers & Telemetry:** `app/ai/guardrails.py`, `app/ai/providers.py`, `app/ai/logging.py`.
