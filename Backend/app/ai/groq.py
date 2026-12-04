"""GroqCloud chat-completions adapter."""

from __future__ import annotations

import re
from threading import local

import httpx

from app.ai.provider_contract import (
    AIProviderError,
    VerifiedModel,
    rate_limit_headers_from_response,
    retry_at_from_headers,
    safe_provider_error_fields,
)
from app.ai.schemas import provider_json_schema

API_BASE = "https://api.groq.com/openai/v1"
MODEL_LIMITS = {
    "openai/gpt-oss-20b": (131_072, 65_536),
    "openai/gpt-oss-120b": (131_072, 65_536),
}
_SAFE_MODEL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,249}$")


def _safe_transport_detail(exc):
    cause = exc.__cause__ or exc.__context__
    for _ in range(4):
        if cause is None:
            break
        detail = {"transport_cause_class": type(cause).__name__}
        error_number = getattr(cause, "errno", None)
        if type(error_number) is int:
            detail["transport_errno"] = error_number
        if len(detail) > 1:
            return detail
        cause = cause.__cause__ or cause.__context__
    return {}


class GroqAdapter:
    provider_id = "groq"
    provider_name = "GroqCloud"
    provider_tag = "groqcloud"

    def __init__(self, api_key: str | None, *, client: httpx.Client | None = None,
                 data_profile="PUBLIC_DATA"):
        self._api_key = api_key.strip() if isinstance(api_key, str) and api_key.strip() else None
        self.data_profile = data_profile
        self._owns_client = client is None
        self._client = client or httpx.Client(timeout=httpx.Timeout(45.0, connect=8.0))
        self._completion_state = local()

    @property
    def last_generation_id(self):
        return getattr(self._completion_state, "generation_id", None)

    @property
    def last_resolved_model(self):
        return getattr(self._completion_state, "resolved_model", None)

    @property
    def last_usage(self):
        return getattr(self._completion_state, "usage", None)

    def close(self):
        if self._owns_client:
            self._client.close()

    def _request(self, method, path, *, json_body=None):
        if not self._api_key:
            raise AIProviderError("AI_KEY_MISSING")
        try:
            response = self._client.request(
                method, API_BASE + path,
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=json_body, follow_redirects=False,
            )
        except httpx.TimeoutException:
            raise AIProviderError("AI_PROVIDER_UNAVAILABLE",
                                  diagnostics={"provider": self.provider_id,
                                               "model": json_body.get("model") if isinstance(json_body, dict) else None,
                                               "transport_error": "TIMEOUT"}) from None
        except httpx.NetworkError as exc:
            raise AIProviderError("AI_PROVIDER_UNAVAILABLE",
                                  diagnostics={"provider": self.provider_id,
                                               "model": json_body.get("model") if isinstance(json_body, dict) else None,
                                               "transport_error": "NETWORK",
                                               "transport_class": type(exc).__name__,
                                               **_safe_transport_detail(exc)}) from None
        except httpx.ProtocolError as exc:
            raise AIProviderError("AI_PROVIDER_UNAVAILABLE",
                                  diagnostics={"provider": self.provider_id,
                                               "model": json_body.get("model") if isinstance(json_body, dict) else None,
                                               "transport_error": "PROTOCOL",
                                               "transport_class": type(exc).__name__,
                                               **_safe_transport_detail(exc)}) from None
        if response.status_code == 429:
            try:
                error_payload = response.json()
            except (ValueError, TypeError):
                error_payload = None
            provider_error = safe_provider_error_fields(error_payload)
            retry_at = retry_at_from_headers(
                response.headers, error_type=provider_error.get("provider_error_type"),
            )
            raise AIProviderError("AI_RATE_LIMITED", retry_at=retry_at,
                                  diagnostics={"http_status": 429, "provider": self.provider_id,
                                               **provider_error,
                                               "rate_limit_headers": rate_limit_headers_from_response(
                                                   response.headers)})
        if response.status_code in (401, 403):
            raise AIProviderError(
                "AI_PROVIDER_ACCESS_DENIED",
                diagnostics={"http_status": response.status_code, "provider": self.provider_id},
            )
        if not 200 <= response.status_code < 300:
            try:
                error_payload = response.json()
            except (ValueError, TypeError):
                error_payload = None
            provider_error = safe_provider_error_fields(error_payload)
            diagnostics = {"http_status": response.status_code, "provider": self.provider_id,
                           **provider_error}
            rate_headers = rate_limit_headers_from_response(response.headers)
            if rate_headers:
                diagnostics["rate_limit_headers"] = rate_headers
            if (response.status_code == 413
                    and provider_error.get("provider_error_code") == "rate_limit_exceeded"
                    and provider_error.get("provider_error_type") == "tokens"):
                retry_at = retry_at_from_headers(
                    response.headers,
                    error_type=provider_error.get("provider_error_type"),
                )
                raise AIProviderError("AI_RATE_LIMITED", retry_at=retry_at,
                                      diagnostics=diagnostics)
            raise AIProviderError(
                "AI_PROVIDER_UNAVAILABLE",
                diagnostics=diagnostics,
            )
        try:
            payload = response.json()
        except (ValueError, TypeError):
            raise AIProviderError("AI_PROVIDER_UNAVAILABLE",
                                  diagnostics={"provider": self.provider_id}) from None
        if not isinstance(payload, dict):
            raise AIProviderError("AI_PROVIDER_UNAVAILABLE",
                                  diagnostics={"provider": self.provider_id})
        return payload, response

    def verify_model(self, model_id: str) -> VerifiedModel:
        limits = MODEL_LIMITS.get(model_id)
        if limits is None or not _SAFE_MODEL.fullmatch(model_id):
            raise AIProviderError("AI_MODEL_UNAVAILABLE")
        return VerifiedModel(
            model_id=model_id, provider_id=self.provider_id,
            provider_name=self.provider_name, provider_tag=self.provider_tag,
            context_tokens=limits[0], max_output_tokens=limits[1],
            supports_json_schema=True,
        )

    def complete(self, verified: VerifiedModel, *, messages, schema, max_tokens):
        self._completion_state.generation_id = None
        self._completion_state.resolved_model = None
        self._completion_state.usage = None
        if (not isinstance(verified, VerifiedModel) or verified.provider_id != self.provider_id
                or type(max_tokens) is not int or not 1 <= max_tokens <= verified.max_output_tokens):
            raise AIProviderError("AI_MODEL_UNAVAILABLE")
        payload, _response = self._request("POST", "/chat/completions", json_body={
            "model": verified.model_id,
            "messages": messages,
            "temperature": 0,
            "max_completion_tokens": max_tokens,
            "reasoning_effort": "low",
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "trendscout_ai_output", "strict": True,
                                 "schema": provider_json_schema(schema)},
            },
        })
        choices = payload.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        message = choice.get("message") if isinstance(choice, dict) else None
        finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        generation_id = payload.get("id")
        if isinstance(generation_id, str) and len(generation_id) <= 128:
            self._completion_state.generation_id = generation_id
        resolved_model = payload.get("model")
        if isinstance(resolved_model, str) and _SAFE_MODEL.fullmatch(resolved_model):
            self._completion_state.resolved_model = resolved_model
        usage = payload.get("usage")
        if isinstance(usage, dict):
            input_tokens = usage.get("prompt_tokens")
            output_tokens = usage.get("completion_tokens")
            if (type(input_tokens) is int and input_tokens >= 0
                    and type(output_tokens) is int and output_tokens >= 0):
                self._completion_state.usage = {
                    "input_tokens": input_tokens, "output_tokens": output_tokens,
                }
        if finish_reason == "length":
            raise AIProviderError("AI_INVALID_OUTPUT", usage=self.last_usage,
                                  diagnostics={"finish_reason": "length",
                                               "response_state": "TRUNCATED"})
        if isinstance(message, dict) and message.get("refusal"):
            raise AIProviderError("AI_INVALID_OUTPUT", usage=self.last_usage,
                                  diagnostics={"response_state": "REFUSED"})
        if not isinstance(content, str):
            raise AIProviderError("AI_INVALID_OUTPUT", usage=self.last_usage,
                                  diagnostics={"finish_reason": finish_reason,
                                               "response_state": "MISSING_CONTENT"})
        return content, self.last_usage, None
