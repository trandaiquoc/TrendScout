"""Provider registry, routing, and deterministic synthetic provider."""
from collections import deque

from app.ai.cloudflare import CloudflareWorkersAIAdapter
from app.ai.groq import GroqAdapter
from app.ai.provider_contract import AIProviderError, VerifiedModel

from .contracts import Metadata, ProviderFailure, Task


class Registry:
    def __init__(self):
        self._providers = {}
    def register(self, provider):
        key = provider.metadata.provider_id
        if key in self._providers:
            raise ValueError('duplicate provider')
        self._providers[key] = provider
    def get(self, provider_id, model_id, task):
        provider = self._providers.get(provider_id)
        if provider is None or provider.metadata.model_id != model_id:
            raise ProviderFailure('PROVIDER_UNAVAILABLE')
        if task not in provider.metadata.tasks:
            raise ProviderFailure('PROVIDER_UNAVAILABLE')
        return provider

FAKE_METADATA = Metadata('fake', '1', 'synthetic', '1', frozenset(Task), frozenset({'strict-json'}),
                         4096, 1024, True, True, True,
                         frozenset({'TIMEOUT','RATE_LIMITED','TRANSIENT_PROVIDER_ERROR','PERMANENT_PROVIDER_ERROR','CANCELLED'}))

class FakeProvider:
    def __init__(self, responses, *, clock=None, delay=0):
        self.metadata = FAKE_METADATA
        self.responses = deque(responses)
        self.calls = 0
        self.clock = clock
        self.delay = delay
    def invoke(self, instructions, source_data, *, timeout, max_output_tokens):
        self.calls += 1
        if self.clock and self.delay:
            self.clock.advance(min(self.delay, timeout))
        if self.delay > timeout:
            raise ProviderFailure('TIMEOUT', acknowledged=False)
        if not self.responses:
            raise ProviderFailure('PERMANENT_PROVIDER_ERROR')
        response = self.responses.popleft()
        if isinstance(response, BaseException):
            raise response
        return response


class AIProviderRouter:
    """Try the configured Groq model, then the fixed Cloudflare fallback."""

    data_profile = "PUBLIC_DATA"

    def __init__(self, *, groq_api_key, cloudflare_account_id, cloudflare_api_token,
                 fallback_model_id, data_profile="PUBLIC_DATA", groq_client=None,
                 cloudflare_client=None):
        self.primary = GroqAdapter(
            groq_api_key, client=groq_client, data_profile=data_profile,
        )
        self.fallback = CloudflareWorkersAIAdapter(
            cloudflare_account_id, cloudflare_api_token, client=cloudflare_client,
            data_profile=data_profile,
        )
        self.fallback_model_id = fallback_model_id
        self.data_profile = data_profile
        self._last_provider = None
        self._last_verified = None
        self.last_request_count = 0

    @property
    def last_generation_id(self):
        return getattr(self._last_provider, "last_generation_id", None)

    @property
    def last_resolved_model(self):
        return getattr(self._last_provider, "last_resolved_model", None)

    @property
    def last_verified(self):
        return self._last_verified

    @property
    def last_usage(self):
        return getattr(self._last_provider, "last_usage", None)

    def close(self):
        self.primary.close()
        self.fallback.close()

    def verify_model(self, model_id):
        self._last_provider = None
        self._last_verified = None
        try:
            verified = self.primary.verify_model(model_id)
            self._last_provider = self.primary
            self._last_verified = verified
            return verified
        except AIProviderError as primary_error:
            if primary_error.code == "AI_POLICY_DENIED":
                raise
            try:
                verified = self.fallback.verify_model(self.fallback_model_id)
            except AIProviderError as fallback_error:
                raise AIProviderError(
                    fallback_error.code, retry_at=fallback_error.retry_at,
                    diagnostics=fallback_error.diagnostics,
                ) from None
            self._last_provider = self.fallback
            self._last_verified = verified
            return verified

    def complete(self, verified, *, messages, schema, max_tokens):
        self.last_request_count = 0
        if not isinstance(verified, VerifiedModel):
            raise AIProviderError("AI_MODEL_UNAVAILABLE")
        provider = self.primary if verified.provider_id == self.primary.provider_id else self.fallback
        self._last_provider = provider
        self._last_verified = verified
        try:
            self.last_request_count = 1
            return provider.complete(
                verified, messages=messages, schema=schema, max_tokens=max_tokens,
            )
        except AIProviderError as primary_error:
            if provider is self.fallback or primary_error.code == "AI_POLICY_DENIED":
                raise
            fallback_verified = self.fallback.verify_model(self.fallback_model_id)
            self._last_provider = self.fallback
            self._last_verified = fallback_verified
            self.last_request_count += 1
            try:
                return self.fallback.complete(
                    fallback_verified, messages=messages, schema=schema,
                    max_tokens=min(max_tokens, fallback_verified.max_output_tokens),
                )
            except AIProviderError as fallback_error:
                fallback_diagnostics = fallback_error.diagnostics or {}
                attempts = []
                for attempted_provider, attempted_model, error in (
                    (provider.provider_id, verified.model_id, primary_error),
                    (self.fallback.provider_id, fallback_verified.model_id, fallback_error),
                ):
                    diagnostic = error.diagnostics or {}
                    attempt = {"provider": attempted_provider, "model": attempted_model,
                               "error_code": error.code}
                    for key in ("transport_error", "transport_class", "transport_cause_class",
                                "transport_errno", "http_status", "provider_error_type",
                                "provider_error_code", "provider_error_param",
                                "rate_limit_headers"):
                        if key in diagnostic:
                            attempt[key] = diagnostic[key]
                    attempts.append(attempt)
                raise AIProviderError(
                    fallback_error.code,
                    retry_at=fallback_error.retry_at or primary_error.retry_at,
                    usage=fallback_error.usage,
                    diagnostics={**fallback_diagnostics, "provider_attempts": attempts},
                ) from None
