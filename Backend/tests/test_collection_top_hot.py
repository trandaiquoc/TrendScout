from datetime import datetime, timezone

from app.collections.top_hot import build_collection_top_hot
from app.sources.catalog import WIKIMEDIA_SOURCE_ID


def record(identifier, *, views, date="2026-11-30", country="US", access="all-access",
           eligible=1, snapshot_status="SUCCESS", fetched_at="2026-12-02T00:00:00+00:00"):
    return {
        "id": identifier,
        "keyword": identifier.replace("-", " "),
        "source": WIKIMEDIA_SOURCE_ID,
        "data_mode": "LIVE",
        "observed_at": date,
        "eligible": eligible,
        "evidence": {
            "views_ceil": views,
            "snapshot_status": snapshot_status,
            "fetched_at": fetched_at,
            "observation_date": date,
            "country_scope": country,
            "access": access,
            "project": "en.wikipedia",
        },
    }


def build(records):
    return build_collection_top_hot(
        records,
        collection_id="collection-1",
        collection_name="Test collection",
        generated_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )


def test_ranks_only_comparable_live_pageviews_and_labels_baseline_missing():
    records = [record(f"keyword-{index}", views=index * 100) for index in range(1, 7)]
    records[-1]["top_hot_evidence_id"] = "source-evidence-6"
    result = build(records)

    assert result["status"] == "AVAILABLE"
    assert result["trend_status"] == "INSUFFICIENT_BASELINE"
    assert result["algorithm"] == {
        "id": "collection-observed-volume-rank", "version": "1.0.0",
    }
    cohort = result["cohorts"][0]
    assert cohort["scope"]["unit"] == "approx_pageviews_upper_bound"
    assert cohort["scope"]["country_scope_basis"] == "provider_query_scope"
    assert cohort["support_count"] == 6
    assert [item["keyword_id"] for item in cohort["items"]] == [
        "keyword-6", "keyword-5", "keyword-4", "keyword-3", "keyword-2",
    ]
    assert cohort["items"][0]["evidence_id"] == "source-evidence-6"
    assert result["counts"] == {
        "eligible_keywords": 6, "rankable_keywords": 6, "unrankable_keywords": 0,
        "unrankable_reasons": {},
    }
    assert any("does not prove the audience" in item for item in result["limitations"])


def test_separates_observation_date_and_geography_instead_of_mixing_them():
    result = build([
        record("a", views=30), record("b", views=20),
        record("c", views=10, date="2026-11-29"),
        record("d", views=5, country="GB"),
    ])

    assert result["status"] == "INSUFFICIENT_COMPARABLE_SUPPORT"
    assert len(result["cohorts"]) == 3
    assert all(item["status"] == "INSUFFICIENT_COMPARABLE_SUPPORT"
               and item["items"] == [] for item in result["cohorts"])


def test_zero_is_a_valid_measurement_but_missing_or_invalid_values_are_counted():
    result = build([
        record("zero", views=0), record("one", views=10), record("two", views=20),
        record("missing", views=None), record("negative", views=-1),
        record("ineligible", views=90, eligible=0),
    ])

    assert result["status"] == "AVAILABLE"
    assert result["counts"] == {
        "eligible_keywords": 5, "rankable_keywords": 3, "unrankable_keywords": 2,
        "unrankable_reasons": {"METRIC_NOT_AVAILABLE": 2},
    }
    assert result["cohorts"][0]["items"][-1]["observed_value"] == 0


def test_does_not_rank_partial_or_expired_evidence_and_reports_reasons():
    result = build([
        record("partial-a", views=30, snapshot_status="PARTIAL"),
        record("partial-b", views=20, snapshot_status="FAILED"),
        record("expired-a", views=10, fetched_at="2026-10-01T00:00:00+00:00"),
    ])

    assert result["status"] == "INSUFFICIENT_COMPARABLE_SUPPORT"
    assert result["counts"] == {
        "eligible_keywords": 3, "rankable_keywords": 0, "unrankable_keywords": 3,
        "unrankable_reasons": {
            "EVIDENCE_NOT_CURRENT": 1,
            "SNAPSHOT_NOT_SUCCESS": 2,
        },
    }
