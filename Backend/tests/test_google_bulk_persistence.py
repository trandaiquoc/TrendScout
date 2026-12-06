"""Bulk source contracts survive the existing discovery and collection path."""

from datetime import datetime, timedelta, timezone

from app.collections.source_lineage import build_source_evidence
from app.collections.store import keyword_record
from app.discovery.contracts import ProcessingGrant
from app.discovery.source_results import discover_fetch_results
from app.sources.catalog import GOOGLE_SOURCE_ID

NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def _record():
    return {
        "source_id": GOOGLE_SOURCE_ID,
        "data_source": "GOOGLE_TRENDS",
        "provider_id": "google_trends_public_bigquery",
        "transport_id": "bigquery_rest_and_trends_rss",
        "canonical_keyword": "Reusable bottle",
        "canonical_keyword_identity": "a" * 64,
        "project": "google_trends:US:en",
        "region": "US",
        "language": "en",
        "data_mode": "LIVE",
        "fetched_at": NOW.isoformat(),
        "source_url": "https://trends.google.com/trends/",
        "refresh_date": "2026-12-04",
        "observation_week": "2026-11-29",
        "provider_data_at": None,
        "google_trends_datasets": {
            "google_trends_top_terms": {
                "metric": "relative_search_interest",
                "unit": "index_0_100",
                "historical_weekly_scores": [{
                    "week": "2026-11-29",
                    "mean_relative_interest": 67.0,
                    "dma_count": 180,
                }],
            },
        },
        "google_trends_rss": None,
        "trend_analyses": [{
            "source_id": "google_trends_top_terms",
            "state": "RISING",
            "trend_score": 63,
            "product_opportunity_score": None,
        }],
        "trend_clusters": [],
        "quality_flags": ["RELATIVE_INTEREST_NOT_SEARCH_VOLUME"],
    }


def test_bulk_google_record_is_persistable_without_serp_clusters():
    record = _record()
    # The test fixture's digest uses the same canonical identity contract.
    from app.analysis.keyword_identity import canonical_keyword_digest

    record["canonical_keyword_identity"] = canonical_keyword_digest(
        record["canonical_keyword"]
    )
    row = keyword_record(record, GOOGLE_SOURCE_ID, "LIVE")

    assert row is not None
    assert row["observed_at"].startswith("2026-11-29")
    assert '"google_trends_datasets"' in row["evidence"]
    assert '"trend_analyses"' in row["evidence"]
    assert "search volume" in row["evidence"].lower()
    lineage = build_source_evidence([{
        "source_id": GOOGLE_SOURCE_ID,
        "status": "SUCCESS",
        "data_mode": "LIVE",
        "records": [record],
    }])
    assert lineage["untracked_record_count"] == 0
    assert len(lineage["rows"]) == 1
    field_paths = lineage["rows"][0]["payload"]["retention_lineage"]["keyword_fields"]
    assert any(item["path"] == ["google_trends_datasets"] for item in field_paths)


def test_bulk_google_record_reaches_discovery_with_source_metric_lineage():
    record = _record()
    from app.analysis.keyword_identity import canonical_keyword_digest

    record["canonical_keyword_identity"] = canonical_keyword_digest(
        record["canonical_keyword"]
    )
    source_result = {
        "source_id": GOOGLE_SOURCE_ID,
        "status": "SUCCESS",
        "data_mode": "LIVE",
        "delivery_state": "FRESH",
        "record_count": 1,
        "records": [record],
    }
    grant = ProcessingGrant(
        GOOGLE_SOURCE_ID, True, False, NOW + timedelta(minutes=5), "test-policy",
    )

    result = discover_fetch_results(
        [source_result], now=NOW, processing_grants=(grant,),
    )

    assert result["candidate_count"] == 1
    evidence = result["candidates"][0]["evidence"][0]
    metrics = evidence["source_metrics"]
    assert metrics["google_trends_datasets"]["google_trends_top_terms"]["unit"] == "index_0_100"
    assert metrics["trend_analyses"][0]["product_opportunity_score"] is None
