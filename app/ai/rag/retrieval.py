from __future__ import annotations

import math
import re
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.ai.providers import ModelProviderService
from app.models.ai import AIDocument, AIDocumentChunk, AIEmbedding, AIRetrievalLog


def _tokenize(text: str) -> List[str]:
    return re.findall(r"[\w\u0900-\u097F]+", (text or "").lower())


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def rerank_chunks(
    candidates: List[Dict[str, Any]],
    *,
    top_k: int = 6,
    max_per_document: int = 2,
) -> List[Dict[str, Any]]:
    """
    Rerank candidate chunks using hybrid score and diversity capping per document
    so one long judgment does not crowd out relevant Government Orders or statutory provisions.
    """
    ordered = sorted(candidates, key=lambda x: x["score"], reverse=True)
    selected: List[Dict[str, Any]] = []
    doc_counts: Dict[int, int] = {}

    for item in ordered:
        doc_id = item["document_id"]
        if doc_counts.get(doc_id, 0) >= max_per_document:
            continue
        selected.append(item)
        doc_counts[doc_id] = doc_counts.get(doc_id, 0) + 1
        if len(selected) >= top_k:
            break

    # If capped diversity left fewer than top_k, backfill in score order
    if len(selected) < top_k:
        seen_chunk_ids = {c["chunk_id"] for c in selected}
        for item in ordered:
            if item["chunk_id"] not in seen_chunk_ids:
                selected.append(item)
                seen_chunk_ids.add(item["chunk_id"])
            if len(selected) >= top_k:
                break

    return selected


def retrieve_verified_chunks(
    db: Session,
    *,
    query: str,
    execution_id: str = "",
    document_types: Optional[List[str]] = None,
    recruitment_name: Optional[str] = None,
    top_k: int = 6,
    provider_service: Optional[ModelProviderService] = None,
) -> List[Dict[str, Any]]:
    """
    Hybrid vector + lexical retrieval strictly restricted to verified and indexed AIDocument rows.
    Unverified, rejected, archived, or private documents are excluded by SQL filter.
    """
    q = (
        db.query(AIDocumentChunk, AIDocument, AIEmbedding)
        .join(AIDocument, AIDocument.id == AIDocumentChunk.document_id)
        .outerjoin(AIEmbedding, AIEmbedding.chunk_id == AIDocumentChunk.id)
        .filter(
            AIDocument.is_verified.is_(True),
            AIDocument.status == "indexed",
        )
    )
    if document_types:
        q = q.filter(AIDocument.document_type.in_(document_types))
    if recruitment_name:
        q = q.filter(AIDocument.recruitment_name.ilike(f"%{recruitment_name}%"))

    rows = q.all()
    if not rows:
        return []

    svc = provider_service or ModelProviderService()
    query_tokens = [t for t in _tokenize(query) if len(t) > 1]
    query_token_set = set(query_tokens)

    # Compute local query embedding once, plus remote query embedding if any chunk uses gemini/openai embeddings
    local_q_vec = svc.compute_local_embedding(query)
    remote_q_vecs: Dict[str, List[float]] = {}
    needed_providers = {emb.provider for _c, _d, emb in rows if emb and emb.provider in {"gemini", "openai"}}
    for prov in needed_providers:
        if svc.is_provider_configured(prov):
            try:
                _p, _m, vecs = svc.embed_texts([query], preferred_provider=prov, allow_local_fallback=False)
                if vecs:
                    remote_q_vecs[prov] = vecs[0]
            except Exception:
                pass

    scored: List[Dict[str, Any]] = []
    for chunk, doc, emb in rows:
        chunk_tokens = set(_tokenize(chunk.content + " " + doc.title + " " + doc.case_number))
        overlap_ratio = (len(query_token_set & chunk_tokens) / max(1, len(query_token_set))) if query_token_set else 0.0

        vec_score = 0.0
        if emb and emb.vector_json:
            prov = emb.provider
            if prov in remote_q_vecs and len(remote_q_vecs[prov]) == len(emb.vector_json):
                vec_score = max(0.0, _cosine_similarity(remote_q_vecs[prov], emb.vector_json))
            elif prov == "local_lexical" and len(local_q_vec) == len(emb.vector_json):
                vec_score = max(0.0, _cosine_similarity(local_q_vec, emb.vector_json))

        # Exact legal identifier bonus (case numbers, dates like 2020, 1994, GO numbers)
        exact_bonus = 0.0
        lowered_meta = f"{doc.title} {doc.case_number} {doc.recruitment_name}".lower()
        for tok in query_token_set:
            if tok in lowered_meta and (tok.isdigit() or len(tok) >= 4):
                exact_bonus += 0.06
        exact_bonus = min(0.24, exact_bonus)

        hybrid_score = round(0.55 * overlap_ratio + 0.45 * vec_score + exact_bonus, 4)
        if hybrid_score < 0.08 or (overlap_ratio == 0.0 and exact_bonus == 0.0 and vec_score < 0.22):
            continue

        scored.append(
            {
                "chunk_id": chunk.id,
                "document_id": doc.id,
                "title": doc.title,
                "document_type": doc.document_type,
                "legal_nature": doc.legal_nature,
                "issuing_authority": doc.issuing_authority,
                "recruitment_name": doc.recruitment_name,
                "case_number": doc.case_number,
                "court_name": doc.court_name,
                "order_or_judgment_date": doc.order_or_judgment_date.isoformat() if doc.order_or_judgment_date else "",
                "official_url": doc.official_url,
                "page_number": chunk.page_number,
                "paragraph_ref": chunk.paragraph_ref,
                "content": chunk.content,
                "score": hybrid_score,
            }
        )

    ranked = rerank_chunks(scored, top_k=top_k)

    if execution_id:
        db.add(
            AIRetrievalLog(
                execution_id=execution_id,
                query_text=query[:500],
                retrieved_chunk_ids=[r["chunk_id"] for r in ranked],
                top_score=ranked[0]["score"] if ranked else 0.0,
            )
        )
        db.commit()

    return ranked
