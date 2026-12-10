from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.core.config import Settings, get_settings


class ProviderError(RuntimeError):
    """Base error for AI model provider failures."""


class ProviderNotConfiguredError(ProviderError):
    """Raised when no configured LLM provider API key is available."""


_MODEL_PRICING_PER_1K_TOKENS: Dict[str, tuple[float, float]] = {
    "gemini-3.5-flash-lite": (0.00010, 0.00040),
    "gemini-3.5-flash": (0.00030, 0.00120),
    "gemini-2.5-flash": (0.00015, 0.00060),
    "gemini-2.5-pro": (0.00125, 0.00500),
    "gpt-4o-mini": (0.00015, 0.00060),
    "gpt-4o": (0.00250, 0.01000),
}


@dataclass
class LLMCallResult:
    content: str
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    estimated_cost_usd: float
    latency_ms: int


def estimate_cost_usd(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = _MODEL_PRICING_PER_1K_TOKENS.get(model_name, (0.0005, 0.0015))
    cost = (prompt_tokens / 1000.0) * in_rate + (completion_tokens / 1000.0) * out_rate
    return round(cost, 6)


class ModelProviderService:
    """
    Provider-independent LLM abstraction supporting Google Gemini and OpenAI
    with task-tier routing, bounded retries, timeouts, fallback providers, and cost tracking.
    """

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()

    def get_api_key(self, provider: str) -> str:
        p = provider.strip().lower()
        if p == "gemini":
            return (self.settings.GEMINI_API_KEY or self.settings.GOOGLE_API_KEY).strip()
        if p == "openai":
            return self.settings.OPENAI_API_KEY.strip()
        return ""

    def is_provider_configured(self, provider: str) -> bool:
        return bool(self.get_api_key(provider))

    def configured_providers(self) -> Dict[str, bool]:
        return {
            "gemini": self.is_provider_configured("gemini"),
            "openai": self.is_provider_configured("openai"),
        }

    def resolve_model_name(self, provider: str, tier: str = "chat") -> str:
        p = provider.strip().lower()
        if p == "gemini":
            if tier == "complex":
                return self.settings.AI_COMPLEX_MODEL_GEMINI
            if tier == "embedding":
                return self.settings.AI_EMBEDDING_MODEL_GEMINI
            return self.settings.AI_CHAT_MODEL_GEMINI
        if p == "openai":
            if tier == "complex":
                return self.settings.AI_COMPLEX_MODEL_OPENAI
            if tier == "embedding":
                return self.settings.AI_EMBEDDING_MODEL_OPENAI
            return self.settings.AI_CHAT_MODEL_OPENAI
        raise ProviderError(f"Unsupported provider: {provider}")

    def build_chat_model(self, provider: str, tier: str = "chat", temperature: float = 0.1) -> Any:
        api_key = self.get_api_key(provider)
        if not api_key:
            raise ProviderNotConfiguredError(f"API key not configured for provider '{provider}'.")

        model_name = self.resolve_model_name(provider, tier=tier)
        max_tokens = 240 if tier == "direct" else (1800 if tier == "complex" else 900)
        p = provider.strip().lower()
        if p == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            return ChatGoogleGenerativeAI(
                model=model_name,
                google_api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=self.settings.AI_REQUEST_TIMEOUT_SECONDS,
                max_retries=0,
            )
        if p == "openai":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=model_name,
                api_key=api_key,
                temperature=temperature,
                max_tokens=max_tokens,
                timeout=self.settings.AI_REQUEST_TIMEOUT_SECONDS,
                max_retries=0,
            )
        raise ProviderError(f"Unsupported chat provider: {provider}")

    def invoke_chat(
        self,
        messages: List[Any],
        *,
        tier: str = "chat",
        preferred_provider: Optional[str] = None,
        temperature: float = 0.1,
    ) -> LLMCallResult:
        primary = (preferred_provider or self.settings.AI_PRIMARY_PROVIDER).strip().lower()
        fallback = self.settings.AI_FALLBACK_PROVIDER.strip().lower()
        candidates = [primary]
        if fallback and fallback != primary:
            candidates.append(fallback)

        available = [p for p in candidates if self.is_provider_configured(p)]
        if not available:
            raise ProviderNotConfiguredError(
                "No AI model provider API key is configured. Set GEMINI_API_KEY or OPENAI_API_KEY."
            )

        last_err: Optional[Exception] = None
        for provider in available:
            model_name = self.resolve_model_name(provider, tier=tier)
            attempts = max(1, self.settings.AI_MAX_RETRIES + 1)
            for attempt in range(attempts):
                start = time.perf_counter()
                try:
                    llm = self.build_chat_model(provider, tier=tier, temperature=temperature)
                    resp = llm.invoke(messages)
                    latency_ms = int((time.perf_counter() - start) * 1000)
                    usage = getattr(resp, "usage_metadata", None) or {}
                    prompt_tokens = int(usage.get("input_tokens", 0) or 0)
                    completion_tokens = int(usage.get("output_tokens", 0) or 0)
                    if isinstance(resp.content, str):
                        content = resp.content
                    elif isinstance(resp.content, list):
                        parts = [
                            p.get("text", "") if isinstance(p, dict) else str(p)
                            for p in resp.content
                            if not isinstance(p, dict) or p.get("type", "text") == "text"
                        ]
                        content = "\n".join(part for part in parts if part).strip() or str(resp.content)
                    else:
                        content = str(resp.content)
                    return LLMCallResult(
                        content=content,
                        provider=provider,
                        model=model_name,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        estimated_cost_usd=estimate_cost_usd(model_name, prompt_tokens, completion_tokens),
                        latency_ms=latency_ms,
                    )
                except Exception as exc:
                    last_err = exc
                    if attempt < attempts - 1:
                        time.sleep(0.2 * (attempt + 1))

        raise ProviderError(f"All configured AI providers failed: {last_err}")

    @staticmethod
    def compute_local_embedding(text: str, dims: int = 256) -> List[float]:
        """
        Deterministic L2-normalized hashed character/word n-gram embedding for offline lexical-vector
        hybrid search when external embedding API keys are unavailable. Tagged provider='local_lexical'.
        """
        import hashlib
        import math
        import re

        vec = [0.0] * dims
        cleaned = (text or "").lower().strip()
        if not cleaned:
            return vec
        tokens = re.findall(r"[\w\u0900-\u097F]+", cleaned)
        features: List[str] = list(tokens)
        for tok in tokens:
            if len(tok) >= 4:
                for i in range(len(tok) - 2):
                    features.append(tok[i : i + 3])
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest[:4], "big") % dims
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec))
        if norm > 0:
            vec = [round(v / norm, 6) for v in vec]
        return vec

    def embed_texts(
        self,
        texts: List[str],
        *,
        preferred_provider: Optional[str] = None,
        allow_local_fallback: bool = True,
    ) -> tuple[str, str, List[List[float]]]:
        """
        Generate vector embeddings using Gemini or OpenAI when configured, or deterministic
        local lexical vectors when allow_local_fallback=True and no remote key is present.
        Returns (provider_used, model_name, vectors).
        """
        if not texts:
            return ("none", "none", [])

        primary = (preferred_provider or self.settings.AI_PRIMARY_PROVIDER).strip().lower()
        fallback = self.settings.AI_FALLBACK_PROVIDER.strip().lower()
        candidates = [primary] + ([fallback] if fallback and fallback != primary else [])

        for provider in candidates:
            api_key = self.get_api_key(provider)
            if not api_key:
                continue
            model_name = self.resolve_model_name(provider, tier="embedding")
            try:
                if provider == "gemini":
                    from langchain_google_genai import GoogleGenerativeAIEmbeddings

                    embedder = GoogleGenerativeAIEmbeddings(model=model_name, google_api_key=api_key)
                    return ("gemini", model_name, embedder.embed_documents(texts))
                if provider == "openai":
                    from langchain_openai import OpenAIEmbeddings

                    embedder = OpenAIEmbeddings(model=model_name, api_key=api_key)
                    return ("openai", model_name, embedder.embed_documents(texts))
            except Exception:
                continue

        if allow_local_fallback:
            return (
                "local_lexical",
                "hashed-ngram-256",
                [self.compute_local_embedding(t) for t in texts],
            )
        raise ProviderNotConfiguredError("No embedding provider configured and local fallback disabled.")
