"""Provenance-aware projections for saved source-specific trend evidence."""

from datetime import datetime, timedelta, timezone

from app.discovery.multi_source import build_multi_source_profile
from app.sources.catalog import GOOGLE_SOURCE_ID

NOW = datetime(2026, 11, 26, 12, tzinfo=timezone.utc)
CANONICAL_ID = "a" * 64


def _profile(*, keyword_rows=(), evidence_rows=(), algorithm_results=()):
    return build_multi_source_profile(
        canonical_keyword="wireless headphones",
        canonical_identity=CANONICAL_ID,
        data_mode="LIVE",
        keyword_rows=list(keyword_rows),
        evidence_rows=list(evidence_rows),
        algorithm_results=list(algorithm_results),
        now=NOW,
    )


def _google_evidence(keyword_id, evidence_id="google-evidence"):
    return {
        "id": evidence_id,
        "source_id": GOOGLE_SOURCE_ID,
        "display_name": "Google Trends Public Dataset",
        "external_id": CANONICAL_ID,
        "content_digest": "d" * 64,
        "query_scope": {
            "evidence_kind": "provider_record",
            "data_source": "GOOGLE_TRENDS",
            "discovery_mode": "BIGQUERY_BULK",
            "provider_id": "google_trends_public_bigquery",
            "source_metric_name": "source_specific_trends",
            "source_metric_unit": "multiple_non_comparable_metrics",
            "observation_week": "2026-11-22",
            "provider_data_at": NOW.isoformat(),
            "snapshot_status": "SUCCESS",
        },
        "geography": {"field": "region", "value": "US"},
        "observed_at": NOW,
        "collected_at": NOW,
        "expires_at": NOW + timedelta(days=7),
        "keyword_id": keyword_id,
    }


def _analysis(state="RISING", score=72.0, dataset="google_trends_top_terms"):
    direction = "RISING" if state in {"RISING", "SPIKE", "SEASONAL"} else state
    return {
        "status": "COMPLETED", "source_id": dataset, "state": state,
        "trend_direction": direction, "algorithm_id": "source-trend-state",
        "algorithm_version": "4", "metric": "relative_search_interest",
        "unit": "index_0_100", "trend_score": score,
        "analysis_date": "2026-11-22",
        "explanation": "RISING based on saved weekly relative interest; not search volume.",
    }


def test_missing_evidence_is_not_negative_evidence():
    profile = _profile(keyword_rows=[{
        "id": "keyword-1", "keyword": "wireless headphones", "evidence": {},
    }])
    assert profile["trend_signal_outcomes"] == []
    assert profile["corroboration"]["status"] == "NO_TREND_SIGNAL_EVIDENCE"
    assert all(item["absence_is_negative_evidence"] is False
               for item in profile["source_breakdown"])


def test_saved_bulk_classifications_keep_metric_and_algorithm_lineage():
    profile = _profile(
        keyword_rows=[{
            "id": "keyword-1", "keyword": "wireless headphones",
            "evidence": {"trend_analyses": [_analysis()]},
        }],
        evidence_rows=[_google_evidence("keyword-1")],
    )
    assert len(profile["trend_signal_outcomes"]) == 1
    outcome = profile["trend_signal_outcomes"][0]
    assert outcome["state"] == "RISING"
    assert outcome["trend_score"] == 72
    assert outcome["metric"] == "relative_search_interest"
    assert outcome["unit"] == "index_0_100"
    assert outcome["algorithm_id"] == "source-trend-state"
    assert outcome["comparison_contract"] == [
        "google_trends_top_terms", "relative_search_interest", "index_0_100",
        "source-trend-state", "4", "2026-11-22",
    ]


def test_dma_metric_projection_preserves_units_and_nulls():
    profile = _profile(
        keyword_rows=[{
            "id": "keyword-1", "keyword": "wireless headphones",
            "evidence": {
                "provider_data_at": NOW.isoformat(),
                "fetched_at": NOW.isoformat(),
                "google_trends_datasets": {
                    "google_trends_top_terms": {
                        "latest_observation_week": "2026-11-22",
                        "historical_weekly_scores": [{
                            "week": "2026-11-15", "mean_relative_interest": None,
                            "scored_dma_count": 0, "dma_count": 210,
                        }, {
                            "week": "2026-11-22", "mean_relative_interest": 45,
                            "min_relative_interest": None, "max_relative_interest": 80,
                            "mean_provider_rank": 12, "scored_dma_count": 180,
                            "dma_count": 210,
                        }],
                    },
                },
            },
        }],
        evidence_rows=[_google_evidence("keyword-1")],
    )
    source = next(item for item in profile["source_breakdown"]
                  if item["source_id"] == GOOGLE_SOURCE_ID
                  and item["evidence_status"] == "PRESENT")
    metrics = source["metric_observations"]
    assert {item["metric"] for item in metrics} == {
        "relative_search_interest", "mean_provider_rank",
    }
    assert all(item["unit"] in {"index_0_100", "ordinal_dma_rank"} for item in metrics)
    historical = [item for item in metrics if item["metric"] == "relative_search_interest"]
    assert any(item["value"] is None and item["observation_week"] == "2026-11-15"
               for item in historical)
    assert all(item["coverage"]["dma_count"] == 210 for item in metrics)


def test_distinct_datasets_are_not_deduplicated_into_one_outcome():
    evidence = {
        "trend_analyses": [
            _analysis("RISING", 72, "google_trends_top_terms"),
            _analysis("HOT", 94, "google_trends_top_rising_terms"),
        ],
    }
    evidence["trend_analyses"][1]["trend_direction"] = "STABLE"
    profile = _profile(
        keyword_rows=[{"id": "keyword-1", "keyword": "wireless headphones",
                       "evidence": evidence}],
        evidence_rows=[_google_evidence("keyword-1")],
    )
    assert {item["state"] for item in profile["trend_signal_outcomes"]} == {
        "RISING", "HOT",
    }
    assert len(profile["trend_signal_outcomes"]) == 2
