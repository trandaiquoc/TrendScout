"""Provider adapter contracts using HTTPX transport fixtures."""

import json
import unittest

import httpx

from app.ai.cloudflare import CloudflareWorkersAIAdapter
from app.ai.groq import GroqAdapter
from app.ai.provider import AIProviderRouter
from app.ai.provider_contract import AIProviderError


SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


class ProviderAdapterTests(unittest.TestCase):
    def test_groq_model_verification_and_structured_completion(self):
        def respond(request):
            body = json.loads(request.content)
            self.assertEqual(body["response_format"]["type"], "json_schema")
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

    def test_cloudflare_model_verification_and_usage_mapping(self):
        def respond(request):
            return httpx.Response(200, json={"result": {
                "id": "chatcmpl-fixture", "choices": [{
                    "finish_reason": "stop", "message": {"content": '{"ok":true}'},
                }],
                "usage": {"prompt_tokens": 10, "completion_tokens": 3},
            }})

        client = httpx.Client(transport=httpx.MockTransport(respond))
        adapter = CloudflareWorkersAIAdapter("account", "fixture", client=client)
        verified = adapter.verify_model("@cf/openai/gpt-oss-20b")
        content, usage, retry_at = adapter.complete(
            verified, messages=[], schema=SCHEMA, max_tokens=32,
        )
        self.assertEqual(json.loads(content), {"ok": True})
        self.assertEqual(usage, {"input_tokens": 10, "output_tokens": 3})
        self.assertIsNone(retry_at)
        self.assertEqual(verified.context_tokens, 128_000)

    def test_cloudflare_provider_rate_limit_keeps_retry_metadata(self):
        client = httpx.Client(transport=httpx.MockTransport(
            lambda _request: httpx.Response(429, headers={"Retry-After": "30"}),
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

    def test_router_falls_back_when_groq_access_is_denied(self):
        def groq_response(_request):
            return httpx.Response(403)

        def cloudflare_response(request):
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


if __name__ == "__main__":
    unittest.main()
