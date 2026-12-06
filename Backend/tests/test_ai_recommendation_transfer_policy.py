from datetime import datetime, timedelta, timezone

from app.ai.input_contract import group_keyword_records
from app.ai.provider import FakeProvider
from app.ai.runtime import PUBLIC_DATA, AIConfig, AIService
from app.sources.ai_transfer_policy import recommendation_evidence_allowed
from app.sources.catalog import BING_SOURCE_ID, GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID

NOW = datetime(2026, 12, 5, tzinfo=timezone.utc)
ALLOWED = frozenset({GOOGLE_SOURCE_ID, BING_SOURCE_ID, WIKIMEDIA_SOURCE_ID})


class UnusedStateStore:
    def transact(self, _operation):
        raise AssertionError("input projection must not write state")


def test_google_and_bing_evidence_fail_closed_for_recommendation_transfer():
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
        "data_source": "GOOGLE_TRENDS",
        "provider_id": "serpapi_google_trends_trending_now",
        "plan_id": "google-trending-now-us-en",
    })
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
        "data_source": "GOOGLE_TRENDS",
        "provider_id": "google_trends_public_bigquery",
    })
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
        "data_source": "GOOGLE_SEARCH", "provider_id": "serpapi_google",
        "plan_id": "google-trending-now-us-en",
    })
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {})
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
        "data_source": "GOOGLE_SEARCH", "provider_id": "serpapi_google",
    })
    assert not recommendation_evidence_allowed(BING_SOURCE_ID, {
        "provider_id": "serpapi_bing", "verification_mode": "BING_SERP",
    })


def test_recommendation_input_excludes_google_and_bing_until_transfer_is_approved():
    expiry = (NOW + timedelta(days=3)).isoformat()
    records = [{
        "id": "keyword-physical",
        "keyword": "portable snack concept",
        "normalized": "portable snack concept",
        "source": GOOGLE_SOURCE_ID,
        "observed_at": NOW.isoformat(),
        "data_mode": "LIVE",
        "eligible": True,
        "categories": [],
        "evidence": {},
        "evidence_ids": ["google-trends", "bing-serp"],
        "evidence_expiry": {"google-trends": expiry, "bing-serp": expiry},
        "evidence_context": [
            {
                "evidence_id": "google-trends", "source_id": GOOGLE_SOURCE_ID,
                "collected_at": NOW.isoformat(), "expires_at": expiry,
                "query_scope": {
                    "data_mode": "LIVE", "data_source": "GOOGLE_TRENDS",
                    "provider_id": "serpapi_google_trends_trending_now",
                    "source_metric_name": "google_trends_cluster_metrics",
                },
            },
            {
                "evidence_id": "bing-serp", "source_id": BING_SOURCE_ID,
                "collected_at": NOW.isoformat(), "expires_at": expiry,
                "query_scope": {
                    "data_mode": "LIVE", "provider_id": "serpapi_bing",
                    "verification_mode": "BING_SERP",
                },
            },
        ],
        "algorithm_results": [],
    }]
    groups = group_keyword_records(records, allowed_sources=ALLOWED, now=NOW)
    config = AIConfig(
        enabled=True, collection_model="openai/gpt-oss-20b",
        recommendation_model="openai/gpt-oss-20b",
        allowed_sources=frozenset({WIKIMEDIA_SOURCE_ID}),
        transfer_approved_sources=frozenset({WIKIMEDIA_SOURCE_ID}),
        recommendation_allowed_sources=ALLOWED,
        recommendation_transfer_approved_sources=ALLOWED,
        data_profile=PUBLIC_DATA,
    )
    service = AIService(UnusedStateStore(), config=config, provider=FakeProvider([]),
                        utcnow=lambda: NOW)

    context = service._recommendation_input(
        groups[0], now=NOW, allowed_sources=service._allowed_recommendation_sources,
    )

    assert context["source_ids"] == []
    assert context["evidence_ids"] == []
    assert context["source_evidence_profile"] == []
