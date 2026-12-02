"""Coverage for the one-request synthetic PostgreSQL membership probe."""

from __future__ import annotations

import json
import os

import pytest

from scripts import run_ai_collection_membership_probe as probe


def test_probe_dsn_rejects_non_loopback_hosts():
    with pytest.raises(ValueError, match="loopback"):
        probe._safe_dsn("host=db.example.invalid port=5432 dbname=postgres")


def test_probe_applies_and_reopens_a_model_assignment_in_postgres(monkeypatch, capsys):
    dsn = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL")
    ca_path = os.environ.get("TRENDSCOUT_TEST_POSTGRES_CA")
    if not dsn or not ca_path:
        pytest.skip("isolated loopback PostgreSQL URL and test CA are required")

    from app.ai import provider as provider_module
    from app.ai.provider_contract import VerifiedModel

    class PreviewProvider:
        data_profile = "PUBLIC_DEMO"

        def __init__(self, *_args, **_kwargs):
            self.last_generation_id = None
            self.last_resolved_model = None
            self.completion_calls = 0

        def verify_model(self, model_id):
            return VerifiedModel(
                model_id, "groq", "GroqCloud", "groqcloud", 32_000, 4_000, True,
            )

        def complete(self, _verified, *, messages, schema, max_tokens):
            del schema, max_tokens
            self.completion_calls += 1
            payload = json.loads(messages[1]["content"])
            keyword = payload["keywords"][0]
            collection = next(item for item in payload["collections"]
                              if item["name"] == probe.COLLECTION_NAME)
            self.last_generation_id = "gen-probe0001"
            self.last_resolved_model = probe.MODEL_ID
            response = {
                "classifications": [{
                    "keyword_id": keyword["id"],
                    "collection_id": collection["id"],
                    "score": 0.96,
                    "reason": "The keyword describes a reusable water bottle.",
                }],
                "proposals": [],
            }
            return json.dumps(response), {
                "input_tokens": 320, "output_tokens": 42,
            }, None

        def close(self):
            return None

    providers = []

    def provider_factory(*args, **kwargs):
        provider = PreviewProvider(*args, **kwargs)
        providers.append(provider)
        return provider

    monkeypatch.setenv("TRENDSCOUT_TEST_POSTGRES_URL", dsn)
    monkeypatch.setenv("TRENDSCOUT_TEST_POSTGRES_CA", ca_path)
    monkeypatch.setenv("GROQ_API_KEY", "fixture-key")
    monkeypatch.setattr(provider_module, "AIProviderRouter", provider_factory)

    result = probe.main(["--authorize-live-inference"])

    assert result == 0
    output = json.loads(capsys.readouterr().out.strip())
    assert output["status"] == "PASS"
    assert output["processed"] == 1
    assert output["assigned"] == 1
    assert output["membership_persisted_after_reopen"] is True
    assert output["reserved_requests"] == 1
    assert output["input_tokens"] == 320
    assert output["output_tokens"] == 42
    assert len(providers) == 1
    assert providers[0].completion_calls == 1


def test_probe_requires_loopback_database_before_loading_ai_key(monkeypatch, capsys):
    monkeypatch.delenv("TRENDSCOUT_TEST_POSTGRES_URL", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    result = probe.main(["--authorize-live-inference"])

    assert result == 2
    assert json.loads(capsys.readouterr().out) == {
        "status": "BLOCKED", "error_code": "TEST_POSTGRES_URL_MISSING",
    }
