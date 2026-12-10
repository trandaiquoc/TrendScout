"""Explainable source-scoped trend states for comparable time series."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from math import isfinite
from statistics import median
from typing import Any

ALGORITHM_ID = "source-trend-state"
ALGORITHM_VERSION = "5"
MICROSOFT_ADS_SOURCE_ID = "microsoft_advertising_search_network"
MICROSOFT_ADS_METRIC = "monthly_search_count"
MICROSOFT_ADS_UNIT = "searches_per_month"
YOUTUBE_TRENDS_SOURCE_ID = "google_trends_youtube_search"


@dataclass(frozen=True)
class MetricProfile:
    source_id: str
    metric: str
    unit: str
    cadence_days: int
    value_kind: str
    hot_percentile: float = 0.8
    minimum_history: int = 8
    minimum_seasonal_history: int = 104
    cadence_months: int | None = None


METRIC_PROFILES = {
    ("google_trends_top_terms", "relative_search_interest", "index_0_100"):
        MetricProfile("google_trends_top_terms", "relative_search_interest",
                      "index_0_100", 7, "index"),
    ("google_trends_top_rising_terms", "relative_search_interest", "index_0_100"):
        MetricProfile("google_trends_top_rising_terms", "relative_search_interest",
                      "index_0_100", 7, "index"),
    ("google_trends_youtube_related", "relative_search_interest", "index_0_100"):
        MetricProfile("google_trends_youtube_related", "relative_search_interest",
                      "index_0_100", 7, "index"),
    (YOUTUBE_TRENDS_SOURCE_ID, "relative_search_interest", "index_0_100"):
        MetricProfile(YOUTUBE_TRENDS_SOURCE_ID, "relative_search_interest",
                      "index_0_100", 7, "index"),
    ("wikimedia_pageviews_top_per_country", "pageviews",
     "approx_pageviews_upper_bound"):
        MetricProfile("wikimedia_pageviews_top_per_country", "pageviews",
                      "approx_pageviews_upper_bound", 1, "volume"),
    ("microsoft_advertising_search_network", "monthly_search_count",
     "searches_per_month"):
        MetricProfile(
            "microsoft_advertising_search_network", "monthly_search_count",
            "searches_per_month", 0, "volume", minimum_history=8,
            cadence_months=1,
        ),
}


def classify_trend(
    *,
    source_id: str,
    keyword: str,
    metric: str,
    unit: str,
    analysis_date: date,
    observations: list[dict[str, Any]],
    cohort_observations: list[dict[str, Any]] | None = None,
    top_list_censored: bool = False,
    geography_population_size: int | None = None,
) -> dict[str, Any]:
    """Classify one keyword without blending sources, metrics, or missing rows."""
    profile = METRIC_PROFILES.get((source_id, metric, unit))
    if profile is None:
        return _insufficient("UNSUPPORTED_SOURCE_METRIC", source_id, metric, unit)
    if not isinstance(keyword, str) or not keyword.strip() or type(analysis_date) is not date:
        return _insufficient("INVALID_SCOPE", source_id, metric, unit)
    if type(top_list_censored) is not bool:
        return _insufficient("INVALID_COVERAGE", source_id, metric, unit)
    if (geography_population_size is not None
            and (type(geography_population_size) is not int
                 or geography_population_size < 1)):
        return _insufficient("INVALID_COVERAGE", source_id, metric, unit)

    values, duplicates, conflicts, expected_by_date, missing_values = _normalize(
        observations, profile, analysis_date
    )
    latest_value = values.get(analysis_date)
    hot, cohort_count, popularity_percentile = _popularity(
        keyword, latest_value, cohort_observations, profile, analysis_date,
        geography_population_size,
    ) if latest_value is not None else (None, 0, None)
    hot_score = (round(popularity_percentile * 100, 2)
                 if popularity_percentile is not None else None)
    hot_fields = {
        "computed_hot_score": hot_score,
        "hot_score_metric": "source_cohort_percentile_0_100",
        "hot_score_method": "same_source_metric_censored_cohort_percentile_v1",
        "hot_status": ("HOT" if hot is True else "NOT_HOT" if hot is False
                       else "INSUFFICIENT_COHORT"),
        "cohort_size": cohort_count,
        "popularity_percentile": popularity_percentile,
    }
    expected_dates = [
        _expected_observation_date(analysis_date, profile, offset)
        for offset in range(profile.minimum_history - 1, -1, -1)
    ]
    recent = [values.get(day) for day in expected_dates]
    if any(value is None for value in recent):
        result = _insufficient(
            "INSUFFICIENT_BASELINE", source_id, metric, unit,
            observation_count=sum(value is not None for value in values.values()),
            duplicate_count=duplicates,
            conflict_count=conflicts,
            missing_value_count=missing_values,
            quality_flags=_coverage_flags(top_list_censored, conflicts),
        )
        result.update(hot_fields)
        result["current_value"] = latest_value
        if hot is True:
            result["labels"] = ("INSUFFICIENT_BASELINE", "HOT")
        result["explanation"] = _hot_explanation(
            hot, hot_score, cohort_count, top_list_censored,
            ("Trend state remains unavailable because the monthly baseline is incomplete."
             if profile.cadence_months is not None else
             "Trend state remains unavailable because the weekly baseline is incomplete."),
        )
        return result

    baseline_values = [float(value) for value in recent[:4]]
    recent_values = [float(value) for value in recent[4:]]
    baseline = median(baseline_values)
    current = median(recent_values)
    delta = current - baseline
    if profile.value_kind == "index":
        change = delta
        change_metric = "relative_interest_point_change"
        rising_threshold = 5.0
        spike_threshold = max(10.0, 3 * _mad(baseline_values))
    else:
        if baseline <= 0:
            result = _insufficient(
                "ZERO_OR_MISSING_BASELINE", source_id, metric, unit,
                observation_count=len(values),
                duplicate_count=duplicates,
                conflict_count=conflicts,
                missing_value_count=missing_values,
            )
            result.update(hot_fields)
            result["current_value"] = latest_value
            return result
        change = delta / baseline
        change_metric = "relative_change_ratio"
        rising_threshold = 0.2
        spike_threshold = max(baseline, 3 * _mad(baseline_values))

    state = "RISING" if change >= rising_threshold else (
        "FALLING" if change <= -rising_threshold else "STABLE"
    )
    latest_value = float(values[analysis_date])
    immediate_baseline = recent_values[:-1]
    is_spike = latest_value - median(immediate_baseline) >= max(
        spike_threshold, 3 * _mad(immediate_baseline))
    if is_spike:
        state = "SPIKE"

    seasonal_peak = _seasonal_peak(values, profile, analysis_date)
    seasonal_now = (
        seasonal_peak is not None
        and analysis_date.isocalendar().week == seasonal_peak
        and latest_value >= median(immediate_baseline) * 1.5
    )
    if seasonal_now:
        state = "SEASONAL"
    historical_spikes = _reverted_spikes(values, profile, analysis_date)
    labels = [state]
    if seasonal_peak is not None:
        labels.append("SEASONAL" if seasonal_now else "SEASONAL_PATTERN")
    if historical_spikes:
        labels.append("SPIKE_REVERTED")
    if hot is True:
        labels.append("HOT")
    flags = list(_coverage_flags(top_list_censored, conflicts))
    if top_list_censored:
        flags.append("TOP_LIST_MEMBERSHIP_IS_CENSORED")
    coverage_ratios = [
        len(expected_by_date[day]) / geography_population_size
        for day in expected_dates
        if geography_population_size and expected_by_date.get(day)
    ]
    median_coverage = median(coverage_ratios) if coverage_ratios else None
    if median_coverage is not None and median_coverage < 0.5:
        result = _insufficient(
            "INSUFFICIENT_GEOGRAPHIC_COVERAGE", source_id, metric, unit,
            observation_count=len(values),
            duplicate_count=duplicates,
            conflict_count=conflicts,
            missing_value_count=missing_values,
            median_geographic_coverage=median_coverage,
            popularity_percentile=popularity_percentile,
            quality_flags=tuple(dict.fromkeys(
                flags + ["LOW_GEOGRAPHIC_COVERAGE"]
            )),
        )
        result.update(hot_fields)
        result["current_value"] = latest_value
        if hot is True:
            result["labels"] = ("INSUFFICIENT_GEOGRAPHIC_COVERAGE", "HOT")
        result["explanation"] = _hot_explanation(
            hot, hot_score, cohort_count, top_list_censored,
            "Trend state remains unavailable because the historical geography coverage is low.",
        )
        return result
    return {
        "status": "COMPLETED",
        "source_id": source_id,
        "keyword": keyword.strip(),
        "metric": metric,
        "unit": unit,
        "state": state,
        "trend_direction": (
            "RISING" if change >= rising_threshold else
            "FALLING" if change <= -rising_threshold else "STABLE"
        ),
        "labels": tuple(labels),
        "trend_score": _momentum_score(change, profile),
        "trend_score_metric": "source_scoped_momentum_0_100",
        "trend_score_method": "source_metric_change_normalization_v1",
        **hot_fields,
        "product_opportunity_score": None,
        "change_metric": change_metric,
        "change_value": change,
        "baseline_value": baseline,
        "recent_value": current,
        "current_value": latest_value,
        "analysis_date": analysis_date.isoformat(),
        "observation_window": {
            "cadence_days": profile.cadence_days or None,
            "cadence_months": profile.cadence_months,
            "baseline_start": expected_dates[0].isoformat(),
            "baseline_end": expected_dates[3].isoformat(),
            "recent_start": expected_dates[4].isoformat(),
            "recent_end": expected_dates[7].isoformat(),
        },
        "top_list_censored": top_list_censored,
        "geography_population_size": geography_population_size,
        "observation_count": len(values),
        "baseline_observation_count": len(baseline_values),
        "recent_observation_count": len(recent_values),
        "duplicate_count": duplicates,
        "conflicting_duplicate_count": conflicts,
        "missing_value_count": missing_values,
        "median_geographic_coverage": median_coverage,
        "cohort_size": cohort_count,
        "popularity_percentile": popularity_percentile,
        "seasonal_peak_week": seasonal_peak,
        "reverted_spike_dates": tuple(historical_spikes),
        "quality_flags": tuple(dict.fromkeys(flags)),
        "algorithm_id": ALGORITHM_ID,
        "algorithm_version": ALGORITHM_VERSION,
        "explanation": _explanation(
            state, metric, unit, change, hot, seasonal_peak, historical_spikes,
            hot_score, cohort_count, top_list_censored,
        ),
    }


def classify_microsoft_ads_record(record, *, cohort_records=None):
    """Classify a Microsoft Ads record using only its monthly count history."""
    observations = _microsoft_ads_trend_observations([record])
    if not observations:
        return _insufficient(
            "INVALID_MICROSOFT_ADS_HISTORY", MICROSOFT_ADS_SOURCE_ID,
            MICROSOFT_ADS_METRIC, MICROSOFT_ADS_UNIT,
        )
    current = observations[0]
    peers = _microsoft_ads_trend_observations(cohort_records or [record])
    return classify_trend(
        source_id=MICROSOFT_ADS_SOURCE_ID,
        keyword=current["keyword"],
        metric=MICROSOFT_ADS_METRIC,
        unit=MICROSOFT_ADS_UNIT,
        analysis_date=current["date"],
        observations=observations,
        cohort_observations=peers,
    )


def classify_youtube_search_import(records, *, observation_period_end):
    """Apply v5 cohort popularity to Top rows; preserve Rising growth separately.

    One imported period cannot support historical Trend state. Rising records
    remain provider evidence and are not coerced into relative-interest values.
    """
    if not isinstance(records, (list, tuple)) or len(records) > 500:
        return {}
    try:
        period_end = date.fromisoformat(observation_period_end)
    except (TypeError, ValueError):
        return {}
    observations = []
    for record in records:
        if not isinstance(record, dict):
            continue
        if record.get("source_id") != YOUTUBE_TRENDS_SOURCE_ID:
            continue
        if record.get("property") != "YOUTUBE_SEARCH" or record.get("geography") != "US":
            continue
        if record.get("observation_date") != period_end.isoformat():
            continue
        keyword = record.get("canonical_keyword")
        metrics = record.get("youtube_search_queries")
        top = metrics.get("top") if isinstance(metrics, dict) else None
        value = top.get("relative_search_interest") if isinstance(top, dict) else None
        rank = top.get("provider_rank") if isinstance(top, dict) else None
        if (not isinstance(keyword, str) or not keyword.strip()
                or type(value) is not int or not 0 <= value <= 100
                or type(rank) is not int or rank < 1):
            continue
        observations.append({
            "source_id": YOUTUBE_TRENDS_SOURCE_ID,
            "metric": "relative_search_interest",
            "unit": "index_0_100",
            "date": period_end,
            "geography": "US",
            "keyword": keyword.strip(),
            "value": value,
        })
    result = {}
    for item in observations:
        result[item["keyword"]] = classify_trend(
            source_id=YOUTUBE_TRENDS_SOURCE_ID,
            keyword=item["keyword"],
            metric="relative_search_interest",
            unit="index_0_100",
            analysis_date=period_end,
            observations=[item],
            cohort_observations=observations,
            top_list_censored=True,
        )
    return result


def _microsoft_ads_trend_observations(records):
    rows = []
    if not isinstance(records, list):
        return rows
    for record in records:
        if (not isinstance(record, dict)
                or record.get("source") != MICROSOFT_ADS_SOURCE_ID
                or record.get("data_source") != "MICROSOFT_ADS_AD_INSIGHT"
                or record.get("country_scope") != "US"
                or record.get("network_scope") != "OwnedAndOperatedOnly"
                or record.get("metric_name") != MICROSOFT_ADS_METRIC
                or record.get("metric_unit") != MICROSOFT_ADS_UNIT):
            continue
        keyword = record.get("canonical_keyword")
        history = record.get("monthly_observations")
        if (not isinstance(keyword, str) or not keyword.strip()
                or not isinstance(history, list) or not 1 <= len(history) <= 12):
            continue
        try:
            latest = date.fromisoformat(record.get("observation_month"))
        except (TypeError, ValueError):
            continue
        if latest.day != 1:
            continue
        valid_rows = []
        for offset, item in enumerate(history):
            month_index = latest.year * 12 + latest.month - 1 - offset
            expected = date(month_index // 12, month_index % 12 + 1, 1)
            if (not isinstance(item, dict)
                    or item.get("observation_month") != expected.isoformat()
                    or type(item.get("value")) is not int
                    or item["value"] < 0):
                break
            valid_rows.append({
                "source_id": MICROSOFT_ADS_SOURCE_ID,
                "metric": MICROSOFT_ADS_METRIC,
                "unit": MICROSOFT_ADS_UNIT,
                "date": expected,
                "geography": "US:OwnedAndOperatedOnly",
                "keyword": keyword.strip(),
                "value": item["value"],
            })
        else:
            rows.extend(valid_rows)
    return rows


def classify_google_bulk_records(records, *, observation_week, dma_population):
    """Replay BigQuery weekly aggregates without treating absent terms as zero."""
    if (not isinstance(records, list) or type(observation_week) is not date
            or type(dma_population) is not int or dma_population < 1):
        return {}
    series_by_source = {}
    quality_by_source = {}
    for record in records:
        if not isinstance(record, dict):
            continue
        datasets = record.get("google_trends_datasets")
        if not isinstance(datasets, dict):
            continue
        for source, signal in datasets.items():
            if source not in {"google_trends_top_terms", "google_trends_top_rising_terms"}:
                continue
            history = signal.get("historical_weekly_scores") if isinstance(signal, dict) else None
            if not isinstance(history, list):
                continue
            rows = series_by_source.setdefault(source, [])
            quality = quality_by_source.setdefault(source, {})
            keyword_name = record.get("canonical_keyword")
            keyword_key = keyword_name.casefold() if isinstance(keyword_name, str) else ""
            keyword_quality = quality.setdefault(
                keyword_key,
                {"duplicate_rows": 0, "conflicting_dma_observations": 0},
            )
            for item in history:
                if not isinstance(item, dict):
                    continue
                for field in keyword_quality:
                    value = item.get(field, 0)
                    if type(value) is int and value >= 0:
                        keyword_quality[field] += value
                rows.append({
                    "source_id": source,
                    "metric": "relative_search_interest",
                    "unit": "index_0_100",
                    "date": item.get("week"),
                    "geography": "DMA_COVERAGE_AGGREGATE",
                    # Only score-bearing DMAs support the relative-interest
                    # mean. NULL scores must not inflate geographic coverage.
                    "geography_count": item.get("scored_dma_count"),
                    "value": item.get("mean_relative_interest"),
                    "keyword": record.get("canonical_keyword"),
                })
            current_week = observation_week.isoformat()
            provider_row = next((item for item in reversed(history)
                                 if isinstance(item, dict)
                                 and item.get("week") == current_week), None)
            if provider_row is not None:
                quality.setdefault(keyword_key, {
                    "duplicate_rows": 0, "conflicting_dma_observations": 0,
                })["provider_evidence"] = {
                    "dataset": source,
                    "provider_label": (
                        "PROVIDER_REPORTED_RISING"
                        if source == "google_trends_top_rising_terms"
                        else "PROVIDER_REPORTED_TOP"
                    ),
                    "provider_rank_min": provider_row.get("best_provider_rank"),
                    "provider_rank_max": provider_row.get("worst_provider_rank"),
                    "provider_percent_gain_min": provider_row.get(
                        "min_provider_percent_gain"),
                    "provider_percent_gain_max": provider_row.get(
                        "max_provider_percent_gain"),
                    "provider_ranked_dma_count": provider_row.get("ranked_dma_count"),
                    "provider_percent_gain_dma_count": provider_row.get(
                        "percent_gain_dma_count"),
                    "refresh_date": signal.get("refresh_date"),
                    "observation_week": current_week,
                }
    output = {}
    for source, rows in series_by_source.items():
        cohorts = [row for row in rows if row.get("date") == observation_week.isoformat()]
        current_keywords = {row.get("keyword") for row in cohorts
                            if isinstance(row.get("keyword"), str)}
        for keyword in current_keywords:
            series = [row for row in rows if row.get("keyword") == keyword]
            result = classify_trend(
                source_id=source,
                keyword=keyword,
                metric="relative_search_interest",
                unit="index_0_100",
                analysis_date=observation_week,
                observations=series,
                cohort_observations=cohorts,
                top_list_censored=True,
                geography_population_size=dma_population,
            )
            keyword_quality = quality_by_source.get(source, {}).get(
                keyword.casefold(), {})
            duplicate_rows = keyword_quality.get("duplicate_rows", 0)
            conflicting_dma_observations = keyword_quality.get(
                "conflicting_dma_observations", 0)
            result["duplicate_count"] = result.get("duplicate_count", 0) + duplicate_rows
            result["conflict_count"] = (
                result.get("conflict_count", 0) + conflicting_dma_observations
            )
            flags = list(result.get("quality_flags", ()))
            if duplicate_rows:
                flags.append("PROVIDER_DUPLICATE_ROWS_COMPACTED")
            if conflicting_dma_observations:
                flags.append("CONFLICTING_DMA_METRICS_EXCLUDED")
            result["quality_flags"] = tuple(dict.fromkeys(flags))
            result["provider_evidence"] = keyword_quality.get("provider_evidence")
            evidence = result.get("provider_evidence")
            if isinstance(evidence, dict):
                rank = evidence.get("provider_rank_min")
                gain = evidence.get("provider_percent_gain_min")
                label = evidence.get("provider_label")
                detail = f" Provider evidence: {label}"
                if rank is not None:
                    detail += f", best DMA rank {rank}"
                if gain is not None:
                    detail += f", min DMA percent gain {gain}%"
                result["explanation"] = result.get("explanation", "") + detail + "."
            if result.get("status") == "COMPLETED" and (
                duplicate_rows or conflicting_dma_observations
            ):
                result["explanation"] += (
                    f" Dữ liệu BigQuery đã gộp {duplicate_rows} dòng trùng và loại "
                    f"{conflicting_dma_observations} DMA có metric xung đột."
                )
            output[(source, keyword.casefold())] = result
    return output


def _normalize(observations, profile, analysis_date):
    by_date_geo = {}
    expected = {}
    geography_count_override = {}
    missing_values = 0
    for row in observations if isinstance(observations, list) else ():
        if not isinstance(row, dict):
            continue
        if (row.get("source_id") != profile.source_id
                or row.get("metric") != profile.metric
                or row.get("unit") != profile.unit):
            continue
        observed = row.get("date")
        if isinstance(observed, str):
            try:
                observed = date.fromisoformat(observed)
            except ValueError:
                continue
        if (type(observed) is not date or observed > analysis_date
                or not _matches_observation_cadence(observed, analysis_date, profile)):
            continue
        geography = row.get("geography")
        if not isinstance(geography, str) or not geography:
            continue
        expected.setdefault(observed, set()).add(geography)
        geography_count = row.get("geography_count")
        if (type(geography_count) is int and geography_count > 0):
            geography_count_override[observed] = max(
                geography_count_override.get(observed, 0), geography_count
            )
        value = row.get("value")
        if value is None:
            missing_values += 1
            by_date_geo.setdefault((observed, geography), []).append(None)
            continue
        if (type(value) not in {int, float} or not isfinite(value) or value < 0
                or profile.value_kind == "index" and value > 100):
            continue
        by_date_geo.setdefault((observed, geography), []).append(float(value))

    values_by_date = {}
    duplicates = 0
    conflicts = 0
    for (observed, _geography), values in by_date_geo.items():
        if len(values) > 1:
            duplicates += len(values) - 1
        observed_values = [value for value in values if value is not None]
        if ((observed_values and len(observed_values) != len(values))
                or len(set(observed_values)) > 1):
            conflicts += 1
            continue
        if observed_values:
            values_by_date.setdefault(observed, []).append(observed_values[0])
    values = {day: median(day_values) for day, day_values in values_by_date.items()}
    for observed, count in geography_count_override.items():
        expected[observed].update(f"__aggregate_geo_{index}" for index in range(count - 1))
    return values, duplicates, conflicts, expected, missing_values


def _matches_observation_cadence(observed, analysis_date, profile):
    if profile.cadence_months is not None:
        if observed.day != 1 or analysis_date.day != 1:
            return False
        month_distance = ((analysis_date.year - observed.year) * 12
                          + analysis_date.month - observed.month)
        return month_distance >= 0 and month_distance % profile.cadence_months == 0
    return ((analysis_date - observed).days % profile.cadence_days == 0)


def _expected_observation_date(analysis_date, profile, offset):
    if profile.cadence_months is not None:
        month_index = analysis_date.year * 12 + analysis_date.month - 1
        month_index -= profile.cadence_months * offset
        return date(month_index // 12, month_index % 12 + 1, 1)
    return analysis_date - timedelta(days=profile.cadence_days * offset)


def _popularity(keyword, current, cohort_observations, profile, analysis_date,
                geography_population_size):
    if not isinstance(cohort_observations, list):
        return None, 0, None
    peers = {}
    conflicting_peers = set()
    for row in cohort_observations:
        if not isinstance(row, dict):
            continue
        observed = row.get("date")
        if isinstance(observed, str):
            try:
                observed = date.fromisoformat(observed)
            except ValueError:
                continue
        name, value = row.get("keyword"), row.get("value")
        geography_count = row.get("geography_count")
        if geography_population_size is not None and (
            type(geography_count) is not int
            or geography_count < geography_population_size * 0.5
        ):
            continue
        if (row.get("source_id") == profile.source_id
                and row.get("metric") == profile.metric
                and row.get("unit") == profile.unit
                and observed == analysis_date
                and isinstance(name, str)
                and type(value) in {int, float}
                and isfinite(value) and value >= 0
                and (profile.value_kind != "index" or value <= 100)):
            key = name.casefold()
            numeric_value = float(value)
            if key in peers and peers[key] != numeric_value:
                conflicting_peers.add(key)
            else:
                peers.setdefault(key, numeric_value)
    for key in conflicting_peers:
        peers.pop(key, None)
    if len(peers) < 5 or keyword.casefold() not in peers:
        return None, len(peers), None
    peers[keyword.casefold()] = current
    own = current
    less = sum(value < own for value in peers.values())
    equal = sum(value == own for value in peers.values())
    percentile = (less + 0.5 * equal) / len(peers)
    return percentile >= profile.hot_percentile, len(peers), percentile


def _seasonal_peak(values, profile, analysis_date):
    if profile.cadence_days != 7:
        return None
    expected = [analysis_date - timedelta(days=7 * offset)
                for offset in range(profile.minimum_seasonal_history - 1, -1, -1)]
    if any(day not in values for day in expected):
        return None
    by_year_week = {}
    for day in expected:
        iso = day.isocalendar()
        by_year_week.setdefault((iso.year, iso.week), values[day])
    years = sorted({year for year, _week in by_year_week})[-2:]
    if len(years) != 2:
        return None
    common_weeks = set(week for year, week in by_year_week if year == years[0]) & set(
        week for year, week in by_year_week if year == years[1]
    )
    for week in sorted(common_weeks):
        local = []
        for year in years:
            year_values = [value for (item_year, _), value in by_year_week.items()
                           if item_year == year]
            value = by_year_week[(year, week)]
            if value < median(year_values) * 1.5:
                break
            local.append(value)
        if len(local) == 2:
            return week
    return None


def _reverted_spikes(values, profile, analysis_date):
    if profile.cadence_days != 7:
        return ()
    ordered = sorted(day for day in values if day <= analysis_date)
    events = []
    for index in range(8, len(ordered) - 1):
        window = ordered[index - 8:index + 2]
        if any((right - left).days != profile.cadence_days
               for left, right in zip(window, window[1:])):
            continue
        prior = [values[day] for day in ordered[index - 8:index]]
        spike = values[ordered[index]]
        following = values[ordered[index + 1]]
        center = median(prior)
        threshold = max(10.0, 3 * _mad(prior))
        if spike - center >= threshold and following - center < threshold:
            events.append(ordered[index].isoformat())
    return tuple(events)


def _mad(values):
    center = median(values)
    return median([abs(value - center) for value in values])


def _momentum_score(change, profile):
    """Map same-source momentum to 0–100 without mixing provider units."""
    if profile.value_kind == "index":
        return round(min(100.0, max(0.0, 50.0 + float(change) / 2)), 2)
    magnitude = abs(float(change)) / (1 + abs(float(change)))
    direction = 1 if change > 0 else -1 if change < 0 else 0
    return round(50 + direction * 50 * magnitude, 2)


def _coverage_flags(top_list_censored, conflicts):
    flags = []
    if top_list_censored:
        flags.append("TOP_LIST_CENSORED")
    if conflicts:
        flags.append("CONFLICTING_DUPLICATES_EXCLUDED")
    return tuple(flags)


def _explanation(state, metric, unit, change, hot, seasonal_peak, spikes,
                 hot_score, cohort_size, top_list_censored):
    text = (f"{state} theo {metric} ({unit}); trung vị 4 kỳ gần nhất so với "
            f"4 kỳ baseline cùng nguồn thay đổi {change:.3g}.")
    text += " " + _hot_explanation(
        hot, hot_score, cohort_size, top_list_censored,
        "Trend Score chỉ đo momentum theo cùng metric/source.",
    )
    if seasonal_peak is not None:
        text += f" Có đỉnh lặp theo mùa ở tuần ISO {seasonal_peak}."
    if spikes:
        text += f" Có spike đã giảm tại {', '.join(spikes)}."
    text += " Không phải search volume hay product opportunity score."
    return text


def _hot_explanation(hot, score, cohort_size, top_list_censored, trend_note):
    if score is None:
        hot_note = "Hot không đủ cohort có metric hiện tại và geographic coverage phù hợp."
    else:
        hot_note = (f"Computed Hot Score {score:.2f}/100 là percentile trong cohort "
                    f"cùng nguồn gồm {cohort_size} keyword; đây không phải search volume.")
    if top_list_censored:
        hot_note += " Cohort bị kiểm duyệt bởi top-list membership của provider."
    if hot is True:
        hot_note += " Keyword thuộc ít nhất bách phân vị 80 của cohort."
    elif hot is False:
        hot_note += " Keyword chưa đạt bách phân vị 80 của cohort."
    return f"{hot_note} {trend_note}"


def _insufficient(reason, source_id, metric, unit, **details):
    return {
        "status": "INSUFFICIENT_DATA",
        "reason_code": reason,
        "source_id": source_id,
        "metric": metric,
        "unit": unit,
        "state": None,
        "labels": (),
        "trend_score": None,
        "trend_score_metric": None,
        "trend_score_method": None,
        "product_opportunity_score": None,
        "algorithm_id": ALGORITHM_ID,
        "algorithm_version": ALGORITHM_VERSION,
        **details,
    }
