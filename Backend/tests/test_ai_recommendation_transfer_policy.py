from app.sources.ai_transfer_policy import (
    eligible_source_ids,
    project_public_data_payload,
    recommendation_evidence_allowed,
)
from app.sources.catalog import BING_SOURCE_ID, GOOGLE_SOURCE_ID


def test_google_ai_transfer_only_accepts_bigquery_and_rss_contracts():
    for provider_id in ("google_trends_public_bigquery", "google_trends_rss"):
        assert recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
            "data_source": "GOOGLE_TRENDS",
            "provider_id": provider_id,
        })
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
        "data_source": "GOOGLE_SEARCH", "provider_id": "serpapi_google",
    })
    assert not recommendation_evidence_allowed(GOOGLE_SOURCE_ID, {
        "data_source": "GOOGLE_TRENDS", "provider_id": "serpapi_google_trends",
    })
    assert not recommendation_evidence_allowed(BING_SOURCE_ID, {
        "data_source": "BING_WEBMASTER", "provider_id": "bing_webmaster",
    })
    assert GOOGLE_SOURCE_ID in eligible_source_ids("PUBLIC_DATA", task="classification")
    assert GOOGLE_SOURCE_ID in eligible_source_ids("PUBLIC_DATA", task="recommendation")


def test_public_google_recommendation_payload_is_field_limited_and_preserves_nulls():
    source = GOOGLE_SOURCE_ID
    payload = {
        "keyword_id": "keyword-id",
        "canonical_keyword_identity": "canonical-id",
        "keyword": "reusable water bottles",
        "categories": ["home_goods"],
        "data_mode": "LIVE",
        "source_ids": [source],
        "evidence_ids": ["evidence-id"],
        "source_records": [{
            "source_id": source,
            "platform_id": "google_trends_public_bigquery",
            "data_mode": "LIVE",
            "geography_codes": ["US"],
            "raw_provider_payload": {"credential": "never-transfer"},
        }],
        "source_evidence_profile": [{
            "source_id": source,
            "platform_id": "google_trends_public_bigquery",
            "data_mode": "LIVE",
            "geography": [{"country_code": "US"}],
            "metric_observations": [
                {
                    "metric": "relative_search_interest",
                    "unit": "index_0_100",
                    "value": None,
                    "observation_week": "2026-11-29",
                    "dataset_id": "google_trends_top_terms",
                    "coverage": {"scored_dma_count": 190, "dma_count": 210},
                    "raw_dma_rows": [{"dma_id": "not-approved"}],
                },
            ],
            "source_specific_results": [{"value": 98.0}],
            "credentials": "never-transfer",
        }],
        "credential": "never-transfer",
        "raw_payload": {"response": "never-transfer"},
    }

    projected = project_public_data_payload(
        payload, {source}, task="recommendation",
    )

    assert projected["keyword"] == "reusable water bottles"
    observation = projected["source_evidence_profile"][0]["metric_observations"][0]
    assert observation["value"] is None
    assert observation["observation_week"] == "2026-11-29"
    assert observation["dataset_id"] == "google_trends_top_terms"
    assert observation["coverage"] == {"scored_dma_count": 190, "dma_count": 210}
    assert "credentials" not in projected
    assert "credential" not in projected
    assert "raw_payload" not in projected
    assert "raw_provider_payload" not in projected["source_records"][0]
    assert "raw_dma_rows" not in observation
    assert "source_specific_results" not in projected["source_evidence_profile"][0]


def test_public_google_classification_keeps_normalized_keyword_and_compact_id_only():
    source = GOOGLE_SOURCE_ID
    payload = {
        "id": 1,
        "display_keyword": "reusable water bottles",
        "categories": [],
        "source_ids": [source],
        "data_mode": "LIVE",
        "raw_keyword": "unapproved-provider-string",
        "credentials": "never-transfer",
    }

    projected = project_public_data_payload(
        payload, {source}, task="classification",
    )

    assert projected == {
        "id": 1,
        "display_keyword": "reusable water bottles",
        "categories": [],
        "source_ids": [source],
        "data_mode": "LIVE",
    }
