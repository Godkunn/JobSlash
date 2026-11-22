"""Provider-agnostic OpenAI-compatible LLM & Embeddings client with Gemini defaults & MockMode."""

from __future__ import annotations

import json
import math
import re
from typing import Any, TypeVar

import httpx
import openai
from openai import AsyncOpenAI
from pydantic import BaseModel
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from app.config import Settings, get_settings
from scripts.seed_benchmark import embed_text_deterministic

T = TypeVar("T", bound=BaseModel)


def _is_retryable_llm_error(exc: BaseException) -> bool:
    if isinstance(
        exc,
        (
            openai.RateLimitError,
            openai.APITimeoutError,
            openai.APIConnectionError,
            openai.InternalServerError,
            httpx.TimeoutException,
            httpx.ConnectError,
        ),
    ):
        return True
    if isinstance(exc, openai.APIStatusError):
        return exc.status_code == 429 or exc.status_code >= 500
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return False


def guard_embedding_dimensions(vec: list[float], target_dim: int = 768) -> list[float]:
    """Truncate >target_dim, zero-pad <target_dim, and L2-normalize to unit length."""
    if target_dim <= 0:
        raise ValueError("target_dim must be positive")
    if len(vec) > target_dim:
        out = [float(x) for x in vec[:target_dim]]
    elif len(vec) < target_dim:
        out = [float(x) for x in vec] + [0.0] * (target_dim - len(vec))
    else:
        out = [float(x) for x in vec]

    norm = math.sqrt(sum(x * x for x in out))
    if norm <= 1e-12:
        out = [0.0] * target_dim
        out[0] = 1.0
        return out
    return [x / norm for x in out]


class MockEmbedder:
    """Deterministic feature-hashing embedder for MOCK_MODE=true offline execution."""

    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = dimensions

    def embed(self, text: str) -> list[float]:
        return embed_text_deterministic(text or "", dim=self.dimensions)

    def embed_batch(self, texts: list[str]) -> list[list[float]]:
        return [self.embed(t) for t in texts]


class LLMClient:
    """Retry-safe OpenAI-compatible LLM and 768-dim Embeddings wrapper with Mock fallback."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.dimensions = self.settings.EMBEDDING_DIMENSIONS
        self.batch_size = max(1, min(self.settings.EMBEDDING_BATCH_SIZE, 64))
        self.mock_embedder = MockEmbedder(dimensions=self.dimensions)
        self._llm_client: AsyncOpenAI | None = None
        self._emb_client: AsyncOpenAI | None = None

    @property
    def is_mock(self) -> bool:
        return bool(self.settings.MOCK_MODE)

    def _get_llm_client(self) -> AsyncOpenAI:
        if self._llm_client is None:
            self._llm_client = AsyncOpenAI(
                api_key=self.settings.LLM_API_KEY or "dummy-key",
                base_url=self.settings.LLM_BASE_URL,
                max_retries=0,
            )
        return self._llm_client

    def _get_emb_client(self) -> AsyncOpenAI:
        if self._emb_client is None:
            self._emb_client = AsyncOpenAI(
                api_key=self.settings.effective_embedding_api_key or "dummy-key",
                base_url=self.settings.effective_embedding_base_url,
                max_retries=0,
            )
        return self._emb_client

    @retry(
        retry=retry_if_exception(_is_retryable_llm_error),
        wait=wait_exponential(multiplier=0.05, min=0.05, max=2.0),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    async def _embed_batch_remote(self, batch: list[str]) -> list[list[float]]:
        client = self._get_emb_client()
        response = await client.embeddings.create(
            model=self.settings.EMBEDDING_MODEL,
            input=batch,
            dimensions=self.dimensions,
        )
        ordered = sorted(response.data, key=lambda item: getattr(item, "index", 0))
        return [
            guard_embedding_dimensions(list(item.embedding), target_dim=self.dimensions)
            for item in ordered
        ]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a list of texts in batches of EMBEDDING_BATCH_SIZE (20-32) with 768-dim L2 guard."""
        if not texts:
            return []
        if self.is_mock:
            return self.mock_embedder.embed_batch(texts)

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            batch_vecs = await self._embed_batch_remote(batch)
            vectors.extend(batch_vecs)
        return vectors

    async def embed_query(self, text: str) -> list[float]:
        """Embed a single search query into a 768-dim L2-normalized vector."""
        if self.is_mock:
            return self.mock_embedder.embed(text)
        res = await self.embed_texts([text])
        return res[0] if res else self.mock_embedder.embed("")

    @retry(
        retry=retry_if_exception(_is_retryable_llm_error),
        wait=wait_exponential(multiplier=0.05, min=0.05, max=2.0),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    async def chat_completion(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        temperature: float = 0.1,
        response_format: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Execute an OpenAI-compatible chat completion with optional tool definitions."""
        if self.is_mock:
            return {
                "role": "assistant",
                "content": "Mock LLM response.",
                "tool_calls": [],
            }

        client = self._get_llm_client()
        kwargs: dict[str, Any] = {
            "model": self.settings.LLM_MODEL,
            "messages": messages,
            "temperature": temperature,
        }
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if response_format is not None:
            kwargs["response_format"] = response_format

        resp = await client.chat.completions.create(**kwargs)
        choice = resp.choices[0].message
        tool_calls_out: list[dict[str, Any]] = []
        if getattr(choice, "tool_calls", None):
            for tc in choice.tool_calls:
                tool_calls_out.append(
                    {
                        "id": tc.id,
                        "type": getattr(tc, "type", "function"),
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    }
                )
        return {
            "role": "assistant",
            "content": choice.content or "",
            "tool_calls": tool_calls_out,
        }

    async def structured_output(
        self,
        messages: list[dict[str, Any]],
        response_model: type[T],
        temperature: float = 0.0,
    ) -> T:
        """Request JSON output from the LLM and validate into a Pydantic v2 model."""
        if self.is_mock:
            return response_model.model_validate({})

        completion = await self.chat_completion(
            messages=messages,
            temperature=temperature,
            response_format={"type": "json_object"},
        )
        raw_content = (completion.get("content") or "").strip()
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content, flags=re.IGNORECASE).strip()
        try:
            return response_model.model_validate_json(cleaned)
        except Exception:
            parsed = json.loads(cleaned)
            return response_model.model_validate(parsed)


__all__ = [
    "LLMClient",
    "MockEmbedder",
    "guard_embedding_dimensions",
]
