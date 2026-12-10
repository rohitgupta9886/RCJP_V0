# RAG Implementation — RCJP AI Legal Knowledge Centre

## 1. Verified-Only Knowledge Ingestion Pipeline

Implemented in `app/ai/rag/ingestion.py` and `app/ai/rag/retrieval.py`.

1. **Upload & Validation:** Staff uploads PDF or text metadata via `POST /api/v1/ai/knowledge/documents`. Files pass extension allowlist, 5 MB limit, and `%PDF-` / image magic-byte validation (`save_validated_upload`), plus SSRF URL checks (`validate_safe_external_url`).
2. **Text Extraction & Scanned PDF Detection:** `extract_text_from_pdf_bytes()` uses `pypdf.PdfReader` per page (`page_number = 1..N`). If text density falls below threshold (`is_scanned=True`), `try_ocr_image_bytes()` attempts OCR via `pytesseract` when installed or records `scanned_pdf_detected_ocr_pending` without fabricating OCR text.
3. **Human Verification Gate:** Uploaded documents enter `status="awaiting_verification"`, `is_verified=False`. Indexing (`POST /api/v1/ai/knowledge/documents/{doc_id}/index`) rejects unverified documents with HTTP `403`. Only reviewer/admin-verified records enter `ai_document_chunks`.
4. **Intelligent Chunking:** `chunk_pages()` splits text by paragraph/sentence boundaries (`chunk_size=750`, `overlap=100`), attaches `page_number` and `paragraph_ref` (`Page X, Para Y`), and strips indirect prompt-injection directives (`neutralize_untrusted_text`).
5. **Embeddings & Hybrid Retrieval:** `ModelProviderService.embed_texts()` calls Gemini/OpenAI embedding APIs when configured, or computes deterministic L2-normalized 256-dim `local_lexical` vectors when keys are absent. `retrieve_verified_chunks()` combines cosine vector similarity, lexical term overlap, and exact legal identifier bonuses, followed by `rerank_chunks()` diversity capping (`max_per_document=2`) and telemetry logging in `ai_retrieval_logs`.
