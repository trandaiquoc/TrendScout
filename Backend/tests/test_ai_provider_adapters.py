"""Provider adapter contracts using HTTPX transport fixtures."""

import json
import unittest

import httpx

from app.ai.cloudflare import CloudflareWorkersAIAdapter
from app.ai.groq import GroqAdapter
from app.ai.provider import AIProviderRouter
from app.ai.provider_contract import (
    AIProviderError,
    rate_limit_headers_from_response,
    retry_at_from_headers,
)

SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}
SCHEMA_WITH_UNIQUE_ITEMS = {
    "type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"},
                                                  "uniqueItems": True}},
    "required": ["ids"], "additionalProperties": False,
}


class ProviderAdapterTests(unittest.TestCase):
    def test_groq_model_verification_and_structured_completion(self):
        def respond(request):
            body = json.loads(request.content)
            self.assertEqual(body["reasoning_effort"], "low")
            self.assertEqual(body["max_completion_tokens"], 32)
            self.assertNotIn("max_tokens", body)
            self.assertEqual(body["response_format"]["type"], "json_schema")
            self.assertTrue(body["response_format"]["json_schema"]["strict"])
            self.assertEqual(body["response_format"]["json_schema"]["schema"], SCHEMA)
            return httpx.Response(200, json={
                "id": "gen-abc123", "model": "openai/gpt-oss-20b",
                "choices": [{"finish_reason": "stop",
                             "message": {"content": '{"ok":true}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 4},
            })

        client = httpx.Client(transport=httpx.MockTransport(respond))
        adapter = GroqAdapter("fixture", client=client)
        verified = adapter.verify_model("openai/gpt-oss-20b")
        content, usage, retry_at = adapter.complete(
            verified, messages=[], schema=SCHEMA, max_tokens=32,
        )
        self.assertEqual(json.loads(content), {"ok": True})
        self.assertEqual(usage, {"input_tokens": 12, "output_tokens": 4})
        self.assertIsNone(retry_at)
        self.assertEqual(verified.context_tokens, 131_072)
        self.assertEqual(verified.max_output_tokens, 65_536)

    def test_provider_schema_projection_leaves_unique_item_validation_to_app(self):
        expected = {
            "type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["ids"], "additionalProperties": False,
        }

        def groq_response(request):
            body = json.loads(request.content)
            self.assertEqual(body["response_format"]["json_schema"]["schema"], expected)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                "message": {"content": '{"ids":[]}'} }], "usage": {}})

        adapter = GroqAdapter("fixture", client=httpx.Client(transport=httpx.MockTransport(groq_response)))
        adapter.complete(adapter.verify_model("openai/gpt-oss-20b"), messages=[],
                         schema=SCHEMA_WITH_UNIQUE_ITEMS, max_tokens=32)

    def test_provider_schema_projection_leaves_array_bounds_to_app(self):
        schema = {
            "type": "object", "properties": {
                "items": {"type": "array", "items": {"type": "integer"},
                          "minItems": 1, "maxItems": 4, "uniqueItems": True},
            }, "required": ["items"], "additionalProperties": False,
        }
        expected = {
            "type": "object", "properties": {
                "items": {"type": "array", "items": {"type": "integer"}},
            }, "required": ["items"], "additionalProperties": False,
        }

        def respond(request):
            body = json.loads(request.content)
            self.assertEqual(body["response_format"]["json_schema"]["schema"], expected)
            return httpx.Response(200, json={"choices": [{"finish_reason": "stop",
                "message": {"content": '{"ok":true}'}}], "usage": {}})

        adapter = GroqAdapter("fixture", client=httpx.Client(transport=httpx.MockTransport(respond)))
        adapter.complete(adapter.verify_model("openai/gpt-oss-20b"), messages=[],
                         schema=schema, max_tokens=32)

    def test_cloudflare_model_verification_and_usage_mapping(self):
        def respond(request):
            body = json.loads(request.content)
            self.assertEqual(request.url.path,
                             "/client/v4/accounts/account/ai/v1/chat/completions")
            self.assertEqual(body["reasoning_effort"], "low")
            self.assertEqual(body["max_tokens"], 32)
            projected_schema = {
                "type": "object", "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
                "required": ["ids"], "additionalProperties": False,
            }
            self.assertEqual(body["response_format"], {
                "type": "json_schema", "json_schema": projected_schema,
            })
            return httpx.Response(200, json={
                "id": "chatcmpl-fixture", "choices": [{
                    "finish_reason": "stop", "message": {"content": '{"ok":true}'},
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            })

        client = httpx.Client(transport=httpx.MockTransport(respond))
        adapter = CloudflareWorkersAIAdapter("account", "fixture", client=client)
        verified = adapter.verify_model("@cf/openai/gpt-oss-20b")
        content, usage, retry_at = adapter.complete(
            verified, messages=[], schema=SCHEMA_WITH_UNIQUE_ITEMS, max_tokens=32,
        )
        self.assertEqual(json.loads(content), {"ok": True})
        self.assertEqual(usage, {"input_tokens": 10, "output_tokens": 3})
        self.assertIsNone(retry_at)
        self.assertEqual(verified.context_tokens, 128_000)

    def test_cloudflare_provider_rate_limit_keeps_retry_metadata(self):
        client = httpx.Client(transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                429, headers={"Retry-After": "30"},
                json={"success": False, "errors": [{
                    "code": 1015, "message": "private rate limit details",
                }]},
            ),
        ))
        adapter = CloudflareWorkersAIAdapter("account", "fixture", client=client)
        with self.assertRaises(AIProviderError) as caught:
            adapter.complete(
                adapter.verify_model("@cf/openai/gpt-oss-20b"),
                messages=[], schema=SCHEMA, max_tokens=32,
            )
        self.assertEqual(caught.exception.code, "AI_RATE_LIMITED")
        self.assertIsNotNone(caught.exception.retry_at)
        self.assertEqual(caught.exception.diagnostics["http_status"], 429)
        self.assertEqual(caught.exception.diagnostics["provider_error_code"], 1015)
        self.assertNotIn("private", repr(caught.exception.diagnostics))

    def test_groq_token_budget_413_is_rate_limited_and_keeps_reset_headers(self):
        response_headers = {
            "X-RateLimit-Limit-Tokens": "8000",
            "X-RateLimit-Remaining-Tokens": "0",
            "X-RateLimit-Reset-Tokens": "7.66s",
        }
        client = httpx.Client(transport=httpx.MockTransport(
            lambda _request: httpx.Response(413, headers=response_headers, json={"error": {
                "type": "tokens", "code": "rate_limit_exceeded",
                "message": "private token budget details",
            }}),
        ))
        adapter = GroqAdapter("fixture", client=client)
        with self.assertRaises(AIProviderError) as caught:
            adapter.complete(
                adapter.verify_model("openai/gpt-oss-20b"),
                messages=[], schema=SCHEMA, max_tokens=32,
            )

        self.assertEqual(caught.exception.code, "AI_RATE_LIMITED")
        self.assertEqual(caught.exception.diagnostics["http_status"], 413)
        self.assertEqual(caught.exception.diagnostics["provider_error_type"], "tokens")
        self.assertEqual(caught.exception.diagnostics["rate_limit_headers"], {
            "x-ratelimit-limit-tokens": "8000",
            "x-ratelimit-remaining-tokens": "0",
            "x-ratelimit-reset-tokens": "7.66s",
        })
        self.assertIsNotNone(caught.exception.retry_at)
        self.assertNotIn("private", repr(caught.exception.diagnostics))

    def test_rate_limit_reset_header_is_not_invented_without_limit_type(self):
        headers = {"x-ratelimit-reset-tokens": "7.66s"}
        self.assertIsNone(retry_at_from_headers(headers))
        self.assertEqual(rate_limit_headers_from_response(headers), headers)

    def test_router_falls_back_when_groq_access_is_denied(self):
        def groq_response(_request):
            return httpx.Response(403)

        def cloudflare_response(request):
            body = json.loads(request.content)
            if body["response_format"] != {"type": "json_schema", "json_schema": SCHEMA}:
                return httpx.Response(400)
            return httpx.Response(200, json={"result": {
                "choices": [{"finish_reason": "stop",
                             "message": {"content": '{"ok":true}'}}],
                "usage": {"prompt_tokens": 8, "completion_tokens": 2},
            }})

        router = AIProviderRouter(
            groq_api_key="fixture", cloudflare_account_id="account",
            cloudflare_api_token="fixture", fallback_model_id="@cf/openai/gpt-oss-20b",
            groq_client=httpx.Client(transport=httpx.MockTransport(groq_response)),
            cloudflare_client=httpx.Client(transport=httpx.MockTransport(cloudflare_response)),
        )
        verified = router.verify_model("openai/gpt-oss-20b")
        self.assertEqual(verified.provider_id, "groq")
        content, usage, _retry_at = router.complete(
            verified, messages=[], schema=SCHEMA, max_tokens=32,
        )
        self.assertEqual(verified.provider_id, "groq")
        self.assertEqual(router.last_verified.model_id, "@cf/openai/gpt-oss-20b")
        self.assertEqual(json.loads(content), {"ok": True})
        self.assertEqual(usage, {"input_tokens": 8, "output_tokens": 2})

    def test_router_records_both_provider_timeouts_without_response_content(self):
        def timeout(request):
            raise httpx.ReadTimeout("provider timed out", request=request)

        router = AIProviderRouter(
            groq_api_key="fixture", cloudflare_account_id="account",
            cloudflare_api_token="fixture", fallback_model_id="@cf/openai/gpt-oss-20b",
            groq_client=httpx.Client(transport=httpx.MockTransport(timeout)),
            cloudflare_client=httpx.Client(transport=httpx.MockTransport(timeout)),
        )
        verified = router.verify_model("openai/gpt-oss-20b")
        with self.assertRaises(AIProviderError) as caught:
            router.complete(verified, messages=[], schema=SCHEMA, max_tokens=32)

        self.assertEqual(caught.exception.code, "AI_PROVIDER_UNAVAILABLE")
        self.assertEqual(router.last_request_count, 2)
        self.assertEqual(caught.exception.diagnostics["provider"], "cloudflare_workers_ai")
        self.assertEqual(caught.exception.diagnostics["transport_error"], "TIMEOUT")
        self.assertEqual(caught.exception.diagnostics["provider_attempts"], [
            {"provider": "groq", "model": "openai/gpt-oss-20b",
             "error_code": "AI_PROVIDER_UNAVAILABLE", "transport_error": "TIMEOUT"},
            {"provider": "cloudflare_workers_ai", "model": "@cf/openai/gpt-oss-20b",
             "error_code": "AI_PROVIDER_UNAVAILABLE", "transport_error": "TIMEOUT"},
        ])

    def test_router_records_only_safe_transport_classes_for_network_errors(self):
        def connect_error(request):
            error = httpx.ConnectError("secret request details must not persist", request=request)
            error.__cause__ = PermissionError(1, "secret socket detail")
            raise error

        router = AIProviderRouter(
            groq_api_key="fixture", cloudflare_account_id="account",
            cloudflare_api_token="fixture", fallback_model_id="@cf/openai/gpt-oss-20b",
            groq_client=httpx.Client(transport=httpx.MockTransport(connect_error)),
            cloudflare_client=httpx.Client(transport=httpx.MockTransport(connect_error)),
        )
        verified = router.verify_model("openai/gpt-oss-20b")
        with self.assertRaises(AIProviderError) as caught:
            router.complete(verified, messages=[], schema=SCHEMA, max_tokens=32)

        diagnostics = caught.exception.diagnostics
        self.assertEqual(diagnostics["transport_error"], "NETWORK")
        self.assertEqual(diagnostics["transport_class"], "ConnectError")
        self.assertEqual(diagnostics["transport_cause_class"], "PermissionError")
        self.assertEqual(diagnostics["transport_errno"], 1)
        self.assertEqual([attempt["transport_class"]
                          for attempt in diagnostics["provider_attempts"]],
                         ["ConnectError", "ConnectError"])
        self.assertNotIn("secret request details", repr(diagnostics))

    def test_router_retains_safe_provider_error_fields_without_messages(self):
        def groq_bad_request(_request):
            return httpx.Response(400, json={"error": {
                "type": "invalid_request_error", "code": "json_validate_failed",
                "param": "max_tokens", "message": "secret prompt details",
            }})

        def cloudflare_bad_request(_request):
            return httpx.Response(400, json={"success": False, "errors": [{
                "code": 10049, "message": "secret request body",
            }]})

        router = AIProviderRouter(
            groq_api_key="fixture", cloudflare_account_id="account",
            cloudflare_api_token="fixture", fallback_model_id="@cf/openai/gpt-oss-20b",
            groq_client=httpx.Client(transport=httpx.MockTransport(groq_bad_request)),
            cloudflare_client=httpx.Client(transport=httpx.MockTransport(cloudflare_bad_request)),
        )
        verified = router.verify_model("openai/gpt-oss-20b")
        with self.assertRaises(AIProviderError) as caught:
            router.complete(verified, messages=[], schema=SCHEMA, max_tokens=32)

        diagnostics = caught.exception.diagnostics
        self.assertEqual(diagnostics["provider_attempts"][0]["provider_error_code"],
                         "json_validate_failed")
        self.assertEqual(diagnostics["provider_attempts"][0]["provider_error_param"],
                         "max_tokens")
        self.assertEqual(diagnostics["provider_attempts"][1]["provider_error_code"], 10049)
        self.assertNotIn("secret", repr(diagnostics))

    def test_router_preserves_primary_retry_after_when_fallback_times_out(self):
        def groq_rate_limited(_request):
            return httpx.Response(429, headers={"Retry-After": "30"}, json={"error": {
                "type": "tokens", "code": "rate_limit_exceeded",
                "message": "private TPM limit details",
            }})

        def cloudflare_timeout(request):
            raise httpx.ReadTimeout("fallback timed out", request=request)

        router = AIProviderRouter(
            groq_api_key="fixture", cloudflare_account_id="account",
            cloudflare_api_token="fixture", fallback_model_id="@cf/openai/gpt-oss-20b",
            groq_client=httpx.Client(transport=httpx.MockTransport(groq_rate_limited)),
            cloudflare_client=httpx.Client(transport=httpx.MockTransport(cloudflare_timeout)),
        )
        verified = router.verify_model("openai/gpt-oss-20b")
        with self.assertRaises(AIProviderError) as caught:
            router.complete(verified, messages=[], schema=SCHEMA, max_tokens=32)

        self.assertEqual(caught.exception.code, "AI_PROVIDER_UNAVAILABLE")
        self.assertIsNotNone(caught.exception.retry_at)
        self.assertEqual(caught.exception.diagnostics["provider_attempts"][0]["error_code"],
                         "AI_RATE_LIMITED")
        self.assertEqual(caught.exception.diagnostics["provider_attempts"][0]["provider_error_type"],
                         "tokens")
        self.assertEqual(caught.exception.diagnostics["provider_attempts"][0]["provider_error_code"],
                         "rate_limit_exceeded")
        self.assertNotIn("private", repr(caught.exception.diagnostics))
        self.assertEqual(caught.exception.diagnostics["provider_attempts"][1]["transport_error"],
                         "TIMEOUT")


if __name__ == "__main__":
    unittest.main()
