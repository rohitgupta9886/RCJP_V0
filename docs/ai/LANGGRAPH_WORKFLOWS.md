# LangGraph Workflows — RCJP AI Platform

All 7 domain modules run as independent `StateGraph` workflows orchestrated cleanly by `AIOrchestrator` (`app/ai/orchestrator.py`).

```mermaid
flowchart TD
    ORCH["Central AIOrchestrator (StateGraph)"] --> LA["LegalAssistantGraph (12 nodes)"]
    ORCH --> DA["DocumentAnalyzerGraph (15 nodes + HITL)"]
    ORCH --> RA["RecruitmentAnalyzerGraph (11 nodes)"]
    ORCH --> GA["GrievanceAssistantGraph (10 nodes + HITL)"]
    ORCH --> CA["ContentAssistantGraph (5 nodes + HITL)"]
    ORCH --> PA["PetitionAssistantGraph (5 nodes + HITL)"]
    ORCH --> NM["NewsMonitorGraph (11 nodes + HITL)"]
```

## Implemented Workflows

| Workflow | Module Path | Nodes & Key Mechanics |
|---|---|---|
| `LegalAssistantGraph` | `app/ai/workflows/legal_assistant.py` | 12 nodes: receive, EN/HI/mixed detect, classify, query rewrite, dual verified RAG retrieve, rerank, relevance check (conditional insufficient-evidence branch), grounded answer, claim verification, citation format |
| `DocumentAnalyzerGraph` | `app/ai/workflows/document_analyzer.py` | 15 nodes: PDF/image validation, pypdf extraction, scanned PDF detection, OCR hook, legal nature classification, provisions/paragraphs extraction, cross-doc comparison, `interrupt()` human review, publish/reject |
| `RecruitmentAnalyzerGraph` | `app/ai/workflows/recruitment_analyzer.py` | 11 nodes: deterministic Python cutoff math, category normalization (`UR/Gen -> OPEN`), stage detection, anomaly & missing-data categorization, chart JSON generation |
| `GrievanceAssistantGraph` | `app/ai/workflows/grievance_assistant.py` | 10 nodes: private candidate draft generation, agency/exam/stage classification, verified rule retrieval, missing info & doc checklist, `interrupt()` reviewer approval |
| `ContentAssistantGraph` | `app/ai/workflows/content_assistant.py` | 5 nodes: translation EN<->HI & 6 tone options (`formal`, `legal`, `educational`, `public_awareness`, `institutional`, `concise`) + HITL approval |
| `PetitionAssistantGraph` | `app/ai/workflows/petition_assistant.py` | 5 nodes: aggregates approved `Demand` rows + verified legal citations, builds ReportLab PDF memorandums (`build_memorandum_pdf_bytes`), HITL approval before creating `Memorandum` |
| `NewsMonitorGraph` | `app/ai/workflows/news_monitor.py` | 11 nodes: permitted `AISource` lookup, SSRF URL block, SHA-256 deduplication, classification, EN/HI summary, `interrupt()` admin approval before publishing `Announcement` |
