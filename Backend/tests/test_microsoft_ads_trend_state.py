from datetime import date, datetime, timezone

from app.algorithms.trend_state import classify_microsoft_ads_record, classify_trend
from app.sources.microsoft_ads.ad_insight import normalize_ideas

SOURCE_ID = "microsoft_advertising_search_network"
METRIC = "monthly_search_count"
UNIT = "searches_per_month"


def observation(month, keyword="portable espresso maker", value=100):
    return {
        "source_id": SOURCE_ID,
        "metric": METRIC,
        "unit": UNIT,
        "date": month,
        "geography": "US:OwnedAndOperatedOnly",
        "keyword": keyword,
        "value": value,
    }


def months(start_year=2026, start_month=4, count=8):
    result = []
    year, month = start_year, start_month
    for _ in range(count):
        result.append(date(year, month, 1))
        month += 1
        if month == 13:
            year += 1
            month = 1
    return result


def test_monthly_volume_growth_uses_separate_absolute_count_cohort():
    dates = months()
    rows = [observation(day, value=100 if index < 4 else 200)
            for index, day in enumerate(dates)]
    result = classify_trend(
        source_id=SOURCE_ID,
        keyword="portable espresso maker",
        metric=METRIC,
        unit=UNIT,
        analysis_date=dates[-1],
        observations=rows,
    )
    assert result["status"] == "COMPLETED"
    assert result["state"] == "RISING"
    assert result["change_metric"] == "relative_change_ratio"
    assert result["baseline_value"] == 100
    assert result["recent_value"] == 200
    assert result["current_value"] == 200
    assert result["observation_window"]["cadence_months"] == 1
    assert result["observation_window"]["cadence_days"] is None


def test_high_volume_without_growth_is_stable_and_missing_month_is_insufficient():
    dates = months()
    rows = [observation(day, value=10_000) for day in dates]
    stable = classify_trend(
        source_id=SOURCE_ID, keyword="portable espresso maker", metric=METRIC,
        unit=UNIT, analysis_date=dates[-1], observations=rows,
    )
    assert stable["state"] == "STABLE"
    assert stable["trend_direction"] == "STABLE"

    insufficient = classify_trend(
        source_id=SOURCE_ID, keyword="portable espresso maker", metric=METRIC,
        unit=UNIT, analysis_date=dates[-1], observations=[rows[-1]],
    )
    assert insufficient["status"] == "INSUFFICIENT_DATA"
    assert insufficient["reason_code"] == "INSUFFICIENT_BASELINE"
    assert insufficient["state"] is None


def test_missing_value_conflict_and_nonfirst_day_do_not_create_rising():
    dates = months()
    rows = [observation(day, value=100 if index < 4 else 250)
            for index, day in enumerate(dates)]
    rows[3] = observation(dates[3], value=None)
    rows.append(observation(dates[-1], value=400))
    rows.append(observation(date(2026, 11, 2), value=900))
    result = classify_trend(
        source_id=SOURCE_ID, keyword="portable espresso maker", metric=METRIC,
        unit=UNIT, analysis_date=dates[-1], observations=rows,
    )
    assert result["status"] == "INSUFFICIENT_DATA"
    assert result["reason_code"] == "INSUFFICIENT_BASELINE"
    assert result["state"] is None
    assert result["conflict_count"] == 1


def test_provider_record_is_replayed_as_monthly_absolute_volume():
    dates = months()
    latest_first = [200, 200, 200, 200, 100, 100, 100, 100, 100, 100, 100, 100]
    records, rejected = normalize_ideas(
        {"KeywordIdeas": [{"Keyword": "portable espresso maker",
                           "MonthlySearchCounts": latest_first}]},
        fetched_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
        seeds=["portable espresso maker"],
        now=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    assert rejected == 0
    assert records[0]["monthly_observations"][0]["observation_month"] == dates[-1].isoformat()
    result = classify_microsoft_ads_record(records[0])
    assert result["status"] == "COMPLETED"
    assert result["state"] == "RISING"
    assert result["change_metric"] == "relative_change_ratio"
    assert result["observation_count"] == 12
