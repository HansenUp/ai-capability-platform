"""Explicit synthetic-only remote model validation; never a default/local fallback.

The caller owns the single inference lane and admission/quality gates. This module
only validates transport and response structure, never semantic correctness. No
automatic retries: a lost response is UNKNOWN and must not create a second run.
"""

from __future__ import annotations

import math
import os
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any

import httpx

from runtime import net


class ExternalValidationError(ValueError):
    def __init__(self, code: str, outcome: str = "failed") -> None:
        super().__init__(code)
        self.code = code
        self.outcome = outcome


@dataclass(frozen=True)
class EndpointConfig:
    base_url: str
    model: str
    api_key: str = field(repr=False)
    expected_response_model: str | None = None

    def __post_init__(self) -> None:
        try:
            url = httpx.URL(self.base_url)
            valid = (
                url.scheme in {"http", "https"}
                and bool(url.host)
                and not url.userinfo
                and not url.query
                and not url.fragment
                and url.path.rstrip("/").endswith("/v1")
                and bool(self.model.strip())
                and bool(self.api_key.strip())
                and (
                    self.expected_response_model is None
                    or (isinstance(self.expected_response_model, str) and bool(self.expected_response_model.strip()))
                )
                and not any(c in self.api_key for c in "\r\n")
            )
        except (ValueError, TypeError, httpx.InvalidURL):
            valid = False
        if not valid:
            raise ExternalValidationError("EXTERNAL_VALIDATION_CONFIG_INVALID")


@dataclass(frozen=True)
class ValidationConfig:
    chat: EndpointConfig
    embedding: EndpointConfig
    rerank: EndpointConfig
    enabled: bool = False
    timeout_s: float = 60.0

    def __post_init__(self) -> None:
        if isinstance(self.timeout_s, bool) or not math.isfinite(self.timeout_s) or self.timeout_s <= 0:
            raise ExternalValidationError("EXTERNAL_VALIDATION_CONFIG_INVALID")

    @classmethod
    def from_env(cls) -> ValidationConfig:
        if os.environ.get("RUNTIME_EXTERNAL_VALIDATION_ENABLED") != "1":
            raise ExternalValidationError("EXTERNAL_VALIDATION_DISABLED")
        try:

            def endpoint(kind: str) -> EndpointConfig:
                prefix = f"RUNTIME_EXTERNAL_{kind}_"
                return EndpointConfig(
                    os.environ[prefix + "BASE_URL"],
                    os.environ[prefix + "MODEL"],
                    os.environ[prefix + "API_KEY"],
                    os.environ.get(prefix + "EXPECTED_RESPONSE_MODEL"),
                )

            return cls(
                endpoint("CHAT"),
                endpoint("EMBEDDING"),
                endpoint("RERANK"),
                True,
                float(os.environ.get("RUNTIME_EXTERNAL_VALIDATION_TIMEOUT_S", "60")),
            )
        except (KeyError, ValueError, TypeError):
            raise ExternalValidationError("EXTERNAL_VALIDATION_CONFIG_INVALID") from None


def _finite(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


class ExternalValidationClient:
    def __init__(
        self,
        config: ValidationConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        response_observer: Callable[[Any], None] | None = None,
    ) -> None:
        self.config = config
        self._transport = transport
        self._response_observer = response_observer

    async def _post(self, endpoint: EndpointConfig, path: str, body: dict[str, Any]) -> dict[str, Any]:
        if not self.config.enabled:
            raise ExternalValidationError("EXTERNAL_VALIDATION_DISABLED")
        try:
            # Relative path preserves deployment prefixes such as /qwen3embedding8b/v1.
            async with net.client(
                base_url=endpoint.base_url.rstrip("/") + "/",
                transport=self._transport,
                timeout=httpx.Timeout(self.config.timeout_s),
                follow_redirects=False,
                headers={"Authorization": f"Bearer {endpoint.api_key}"},
            ) as client:
                response = await client.post(path, json={"model": endpoint.model, **body})
            if response.status_code // 100 != 2:
                raise ExternalValidationError(f"EXTERNAL_VALIDATION_HTTP_{response.status_code}")
            result = response.json()
        except ExternalValidationError:
            raise
        except net.EgressDenied:
            raise ExternalValidationError("EXTERNAL_VALIDATION_EGRESS_DENIED") from None
        except httpx.ConnectError:
            raise ExternalValidationError("EXTERNAL_VALIDATION_CONNECT_FAILED") from None
        except (httpx.TimeoutException, httpx.TransportError):
            raise ExternalValidationError("EXTERNAL_VALIDATION_TRANSPORT_UNKNOWN", "unknown") from None
        except (ValueError, UnicodeError):
            raise ExternalValidationError("EXTERNAL_VALIDATION_RESPONSE_INVALID") from None
        if self._response_observer is not None:
            # Trusted local evidence sink only: full decoded provider JSON, never
            # request headers/credentials; mutations cannot affect validation.
            try:
                self._response_observer(deepcopy(result))
            except Exception:
                raise ExternalValidationError("EXTERNAL_VALIDATION_EVIDENCE_FAILED", "unknown") from None
        if not isinstance(result, dict) or "error" in result:
            raise ExternalValidationError("EXTERNAL_VALIDATION_RESPONSE_INVALID")
        if (endpoint.expected_response_model is not None and "model" not in result) or (
            "model" in result and result["model"] != (endpoint.expected_response_model or endpoint.model)
        ):
            raise ExternalValidationError("EXTERNAL_VALIDATION_MODEL_MISMATCH")
        return result

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        max_tokens: int,
        tools: list[dict[str, Any]] | None = None,
        response_format: dict[str, Any] | None = None,
        enable_thinking: bool | None = None,
        tool_choice: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not messages or type(max_tokens) is not int or max_tokens <= 0:
            raise ExternalValidationError("EXTERNAL_VALIDATION_INPUT_INVALID")
        body: dict[str, Any] = {"messages": messages, "max_tokens": max_tokens, "stream": False, "temperature": 0}
        if enable_thinking is not None:
            if type(enable_thinking) is not bool:
                raise ExternalValidationError("EXTERNAL_VALIDATION_INPUT_INVALID")
            body["chat_template_kwargs"] = {"enable_thinking": enable_thinking}
        if tools is not None:
            body["tools"] = tools
        if tool_choice is not None:
            if (
                type(tool_choice) is not dict
                or set(tool_choice) != {"type", "function"}
                or tool_choice["type"] != "function"
                or type(tool_choice["function"]) is not dict
                or set(tool_choice["function"]) != {"name"}
                or type(tool_choice["function"]["name"]) is not str
                or not tools
                or not any(
                    type(t) is dict
                    and t.get("type") == "function"
                    and type(t.get("function")) is dict
                    and t["function"].get("name") == tool_choice["function"]["name"]
                    for t in tools
                )
            ):
                raise ExternalValidationError("EXTERNAL_VALIDATION_INPUT_INVALID")
            body["tool_choice"] = tool_choice
        if response_format is not None:
            body["response_format"] = response_format
        result = await self._post(self.config.chat, "chat/completions", body)
        choices = result.get("choices")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
            raise ExternalValidationError("EXTERNAL_VALIDATION_CHAT_INVALID")
        choice = choices[0]
        if choice.get("finish_reason") not in {"stop", "tool_calls"}:
            raise ExternalValidationError("EXTERNAL_VALIDATION_CHAT_INCOMPLETE")
        message = choice.get("message")
        if not isinstance(message, dict) or message.get("role") != "assistant":
            raise ExternalValidationError("EXTERNAL_VALIDATION_CHAT_INVALID")
        calls = message.get("tool_calls")
        if choice["finish_reason"] == "tool_calls":
            if not isinstance(calls, list) or not calls:
                raise ExternalValidationError("EXTERNAL_VALIDATION_CHAT_INVALID")
            ids: set[str] = set()
            for call in calls:
                function = call.get("function") if isinstance(call, dict) else None
                if (
                    not isinstance(call, dict)
                    or call.get("type") != "function"
                    or not isinstance(call.get("id"), str)
                    or not call["id"]
                    or call["id"] in ids
                    or not isinstance(function, dict)
                    or not isinstance(function.get("name"), str)
                    or not function["name"]
                    or not isinstance(function.get("arguments"), str)
                ):
                    raise ExternalValidationError("EXTERNAL_VALIDATION_CHAT_INVALID")
                ids.add(call["id"])
        elif not isinstance(message.get("content"), str) or not message["content"] or calls:
            raise ExternalValidationError("EXTERNAL_VALIDATION_CHAT_INVALID")
        return result  # Complete content, tool args, reasoning, usage and provider metadata unchanged.

    async def embed(self, texts: list[str]) -> dict[str, Any]:
        if not texts or any(not isinstance(t, str) or not t for t in texts):
            raise ExternalValidationError("EXTERNAL_VALIDATION_INPUT_INVALID")
        result = await self._post(self.config.embedding, "embeddings", {"input": texts, "encoding_format": "float"})
        rows = result.get("data")
        valid = isinstance(rows, list) and len(rows) == len(texts)
        indexes: set[int] = set()
        dimension: int | None = None
        if valid:
            for row in rows:
                if not isinstance(row, dict) or type(row.get("index")) is not int:
                    valid = False
                    break
                vector = row.get("embedding")
                if not isinstance(vector, list) or not vector or not all(_finite(v) for v in vector):
                    valid = False
                    break
                dimension = dimension or len(vector)
                valid = valid and dimension == len(vector)
                indexes.add(row["index"])
        if not valid or indexes != set(range(len(texts))):
            raise ExternalValidationError("EXTERNAL_VALIDATION_EMBEDDING_INVALID")
        return result

    async def rerank(self, query: str, documents: list[str]) -> dict[str, Any]:
        if not isinstance(query, str) or not query or not documents or any(not isinstance(d, str) or not d for d in documents):
            raise ExternalValidationError("EXTERNAL_VALIDATION_INPUT_INVALID")
        result = await self._post(
            self.config.rerank, "rerank", {"query": query, "documents": documents, "top_n": len(documents), "return_documents": False}
        )
        rows = result.get("results")
        if (
            not isinstance(rows, list)
            or len(rows) != len(documents)
            or any(not isinstance(r, dict) or type(r.get("index")) is not int or not _finite(r.get("relevance_score")) for r in rows)
            or {r["index"] for r in rows} != set(range(len(documents)))
        ):
            raise ExternalValidationError("EXTERNAL_VALIDATION_RERANK_INVALID")
        return result
