from datetime import datetime, timezone

from app.collections.top_hot import build_collection_top_hot
from app.sources.catalog import GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID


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
        "id": "collection-observed-volume-rank", "version": "1.2.0",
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
        "analyzed_keywords": 0, "trend_ineligible_analyses": 0,
        "trend_ineligible_reasons": {}, "unrankable_reasons": {},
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
        "analyzed_keywords": 0, "trend_ineligible_analyses": 0,
        "trend_ineligible_reasons": {},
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
        "analyzed_keywords": 0, "trend_ineligible_analyses": 0,
        "trend_ineligible_reasons": {}, "unrankable_reasons": {
            "EVIDENCE_NOT_CURRENT": 1,
            "SNAPSHOT_NOT_SUCCESS": 2,
        },
    }


def test_google_trend_rankings_keep_hot_and_momentum_separate():
    records = []
    for index, (state, score, labels, popularity, value) in enumerate((
        ("STABLE", 50, ["STABLE", "HOT"], 0.96, 90),
        ("RISING", 75, ["RISING"], 0.40, 25),
        ("FALLING", 25, ["FALLING"], 0.60, 20),
    ), start=1):
        records.append({
            "id": f"keyword-{index}",
            "keyword": f"keyword {index}",
            "source": GOOGLE_SOURCE_ID,
            "data_mode": "LIVE",
            "observed_at": "2026-11-29",
            "eligible": 1,
            "evidence": {
                "snapshot_status": "SUCCESS",
                "fetched_at": "2026-12-02T00:00:00+00:00",
                "observation_week": "2026-11-29",
                "trend_analyses": [{
                    "status": "COMPLETED",
                    "source_id": "google_trends_top_terms",
                    "metric": "relative_search_interest",
                    "unit": "index_0_100",
                    "state": state,
                    "trend_direction": state,
                    "labels": labels,
                    "trend_score": score,
                    "computed_hot_score": popularity * 100,
                    "hot_status": "HOT" if popularity >= 0.8 else "NOT_HOT",
                    "current_value": value,
                    "popularity_percentile": popularity,
                    "product_opportunity_score": None,
                    "algorithm_id": "source-trend-state",
                    "algorithm_version": "1",
                    "explanation": f"{state} from relative interest",
                    "quality_flags": ["TOP_LIST_CENSORED"],
                }],
            },
        })

    result = build(records)

    assert result["status"] == "AVAILABLE"
    assert result["counts"]["analyzed_keywords"] == 3
    hot = result["hot_cohorts"][0]
    assert hot["scope"]["metric"] == "relative_search_interest"
    assert [item["keyword_id"] for item in hot["items"]] == ["keyword-1"]
    trends = result["trend_cohorts"][0]
    assert [item["state"] for item in trends["items"]] == ["RISING"]
    assert trends["support_count"] == 1
    assert trends["comparable_keyword_count"] == 3
    assert trends["state_counts"] == {"FALLING": 1, "RISING": 1, "STABLE": 1}
    assert all(item["product_opportunity_score"] is None for item in hot["items"])
    assert "upward" in trends["ranking_basis"]


def test_trending_ranking_excludes_stable_hot_and_falling_keywords():
    records = []
    for index, (state, score, labels) in enumerate((
        ("STABLE", 50, ["STABLE", "HOT"]),
        ("RISING", 55, ["RISING"]),
        ("FALLING", 25, ["FALLING"]),
        ("SPIKE", 80, ["SPIKE"]),
        ("SEASONAL", 65, ["SEASONAL"]),
    ), start=1):
        records.append({
            "id": f"keyword-{index}", "keyword": f"keyword {index}",
            "source": GOOGLE_SOURCE_ID, "data_mode": "LIVE",
            "observed_at": "2026-11-29", "eligible": 1,
            "evidence": {
                "snapshot_status": "SUCCESS",
                "fetched_at": "2026-12-02T00:00:00+00:00",
                "observation_week": "2026-11-29",
                "trend_analyses": [{
                    "status": "COMPLETED",
                    "source_id": "google_trends_top_terms",
                    "metric": "relative_search_interest",
                    "unit": "index_0_100", "state": state,
                    "labels": labels, "trend_score": score,
                    "computed_hot_score": 95 if state == "STABLE" else 40,
                    "hot_status": "HOT" if state == "STABLE" else "NOT_HOT",
                    "current_value": 90 if state == "STABLE" else 20,
                    "popularity_percentile": 0.95 if state == "STABLE" else 0.4,
                    "algorithm_id": "source-trend-state",
                    "algorithm_version": "3",
                }],
            },
        })

    result = build(records)

    assert [item["state"] for item in result["trend_cohorts"][0]["items"]] == [
        "SPIKE", "SEASONAL", "RISING",
    ]
    assert [item["hot_status"] for item in result["hot_cohorts"][0]["items"]] == ["HOT"]
    assert result["trend_cohorts"][0]["state_counts"] == {
        "FALLING": 1, "RISING": 1, "SEASONAL": 1, "SPIKE": 1, "STABLE": 1,
    }


def test_top_hot_ranks_current_popularity_without_historical_baseline():
    records = []
    for index, status in enumerate(("HOT", "NOT_HOT", "HOT"), start=1):
        records.append({
            "id": f"keyword-{index}", "keyword": f"keyword {index}",
            "source": GOOGLE_SOURCE_ID, "data_mode": "LIVE",
            "observed_at": "2026-11-29", "eligible": 1,
            "evidence": {
                "snapshot_status": "SUCCESS",
                "fetched_at": "2026-12-02T00:00:00+00:00",
                "observation_week": "2026-11-29",
                "trend_analyses": [{
                    "status": "INSUFFICIENT_DATA",
                    "reason_code": "INSUFFICIENT_BASELINE",
                    "source_id": "google_trends_top_terms",
                    "metric": "relative_search_interest",
                    "unit": "index_0_100",
                    "state": None,
                    "labels": ["HOT"] if status == "HOT" else [],
                    "trend_score": None,
                    "computed_hot_score": 91 if status == "HOT" else 55,
                    "hot_status": status,
                    "current_value": index * 10,
                    "popularity_percentile": 0.91 if status == "HOT" else 0.55,
                    "algorithm_id": "source-trend-state",
                    "algorithm_version": "5",
                    "explanation": "Current cohort popularity; trend baseline unavailable.",
                }],
            },
        })

    result = build(records)

    assert result["counts"]["analyzed_keywords"] == 0
    assert result["hot_cohorts"][0]["support_count"] == 2
    assert result["hot_cohorts"][0]["comparable_keyword_count"] == 3
    assert [item["keyword_id"] for item in result["hot_cohorts"][0]["items"]] == [
        "keyword-3", "keyword-1",
    ]
    assert result["trend_cohorts"] == []


def test_legacy_serp_search_volume_is_not_a_current_top_hot_metric():
    result = build([{
        "id": "legacy-google",
        "keyword": "legacy term",
        "source": "google_web_serp",
        "data_mode": "LIVE",
        "observed_at": "2026-12-02",
        "eligible": 1,
        "evidence": {
            "snapshot_status": "SUCCESS",
            "fetched_at": "2026-12-02T00:00:00+00:00",
            "observation_date": "2026-12-02",
            "search_volume": 100_000,
            "search_volume_unit": "monthly searches",
        },
    }])

    assert result["cohorts"] == []
    assert result["counts"]["unrankable_reasons"] == {"METRIC_NOT_AVAILABLE": 1}


def test_top_hot_reports_insufficient_trend_baseline_reason():
    for reason in ("INSUFFICIENT_BASELINE", "INSUFFICIENT_GEOGRAPHIC_COVERAGE"):
        row = record(f"short-history-{reason}", views=100)
        row["evidence"]["trend_analyses"] = [{
            "status": "INSUFFICIENT_DATA", "reason_code": reason,
            "source_id": "google_trends_top_terms",
            "metric": "relative_search_interest", "unit": "index_0_100",
        }]

        result = build([row])

        assert result["counts"]["trend_ineligible_analyses"] == 1
        assert result["counts"]["trend_ineligible_reasons"] == {reason: 1}


def test_trend_rankings_reject_failed_or_stale_snapshots():
    valid = {
        "status": "COMPLETED",
        "source_id": "google_trends_top_terms",
        "metric": "relative_search_interest",
        "unit": "index_0_100",
        "state": "RISING",
        "labels": ["RISING"],
        "trend_score": 70,
        "algorithm_id": "source-trend-state",
        "algorithm_version": "1",
    }
    records = [
        {
            "id": "failed", "keyword": "failed", "source": GOOGLE_SOURCE_ID,
            "data_mode": "LIVE", "eligible": 1,
            "evidence": {"snapshot_status": "FAILED",
                         "fetched_at": "2026-12-02T00:00:00+00:00",
                         "observation_week": "2026-11-29",
                         "trend_analyses": [valid]},
        },
        {
            "id": "stale", "keyword": "stale", "source": GOOGLE_SOURCE_ID,
            "data_mode": "LIVE", "eligible": 1,
            "evidence": {"snapshot_status": "SUCCESS",
                         "fetched_at": "2026-11-01T00:00:00+00:00",
                         "observation_week": "2026-11-29",
                         "trend_analyses": [valid]},
        },
    ]

    result = build(records)

    assert result["counts"]["analyzed_keywords"] == 0
    assert result["hot_cohorts"] == []
    assert result["trend_cohorts"] == []
