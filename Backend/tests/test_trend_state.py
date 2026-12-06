"""Expected trend-state outcomes for metric-compatible synthetic histories."""

import unittest
from datetime import date, timedelta

from app.algorithms.trend_state import (
    classify_google_bulk_records,
    classify_trend,
)

SOURCE = "google_trends_top_terms"
METRIC = "relative_search_interest"
UNIT = "index_0_100"
LATEST = date(2026, 11, 29)


def series(values, *, source=SOURCE, metric=METRIC, unit=UNIT):
    start = LATEST - timedelta(days=7 * (len(values) - 1))
    return [{
        "source_id": source,
        "metric": metric,
        "unit": unit,
        "date": start + timedelta(days=7 * index),
        "geography": "DMA-1",
        "value": value,
    } for index, value in enumerate(values)]


def cohort_rows(values, *, source=SOURCE, metric=METRIC, unit=UNIT):
    return [{
        "source_id": source,
        "metric": metric,
        "unit": unit,
        "date": LATEST,
        "keyword": keyword,
        "value": value,
    } for keyword, value in values.items()]


def classify(observations, *, keyword="term", cohort=None):
    return classify_trend(
        source_id=SOURCE,
        keyword=keyword,
        metric=METRIC,
        unit=UNIT,
        analysis_date=LATEST,
        observations=observations,
        cohort_observations=cohort,
        top_list_censored=True,
    )


class TrendStateTests(unittest.TestCase):
    def test_high_popularity_with_low_growth_is_hot_and_stable(self):
        result = classify(series([90] * 8), cohort=cohort_rows({
            "term": 90, "a": 80, "b": 70, "c": 60, "d": 50,
        }))
        self.assertEqual((result["status"], result["state"]), ("COMPLETED", "STABLE"))
        self.assertEqual(result["labels"], ("STABLE", "HOT"))
        self.assertEqual(result["trend_score"], 50)
        self.assertIsNone(result["product_opportunity_score"])

    def test_tied_low_popularity_cohort_is_not_all_labeled_hot(self):
        result = classify(series([10] * 8), cohort=cohort_rows({
            "term": 10, "a": 10, "b": 10, "c": 10, "d": 10,
        }))

        self.assertEqual(result["popularity_percentile"], 0.5)
        self.assertNotIn("HOT", result["labels"])

    def test_low_coverage_keywords_do_not_change_hot_percentile(self):
        cohort = cohort_rows({
            "term": 50, "a": 100, "b": 90, "c": 80, "d": 70,
        })
        for row in cohort:
            row["geography_count"] = 210 if row["keyword"] == "term" else 10

        result = classify_trend(
            source_id=SOURCE,
            keyword="term",
            metric=METRIC,
            unit=UNIT,
            analysis_date=LATEST,
            observations=series([50] * 8),
            cohort_observations=cohort,
            top_list_censored=True,
            geography_population_size=210,
        )

        self.assertIsNone(result["popularity_percentile"])
        self.assertNotIn("HOT", result["labels"])

    def test_conflicting_duplicate_cohort_keyword_is_not_ranked_hot(self):
        cohort = cohort_rows({
            "term": 50, "a": 40, "b": 30, "c": 20, "d": 10,
        })
        cohort.extend(cohort_rows({"Term": 90}))
        for row in cohort:
            row["geography_count"] = 210

        result = classify_trend(
            source_id=SOURCE,
            keyword="term",
            metric=METRIC,
            unit=UNIT,
            analysis_date=LATEST,
            observations=series([50] * 8),
            cohort_observations=cohort,
            top_list_censored=True,
            geography_population_size=210,
        )

        self.assertIsNone(result["popularity_percentile"])
        self.assertNotIn("HOT", result["labels"])

    def test_low_popularity_with_high_growth_is_rising_not_hot(self):
        result = classify(series([10] * 4 + [20] * 4), cohort=cohort_rows({
            "term": 20, "a": 80, "b": 70, "c": 60, "d": 50,
        }))
        self.assertEqual(result["state"], "RISING")
        self.assertNotIn("HOT", result["labels"])
        self.assertEqual(result["change_metric"], "relative_interest_point_change")
        self.assertGreater(result["trend_score"], 50)
        self.assertIsNone(result["product_opportunity_score"])

    def test_sustained_increase_and_decline_are_distinguished(self):
        rising = classify(series([20] * 4 + [30] * 4))
        falling = classify(series([30] * 4 + [20] * 4))
        self.assertEqual(rising["state"], "RISING")
        self.assertEqual(falling["state"], "FALLING")

    def test_median_baseline_resists_one_historical_outlier(self):
        result = classify(series([10, 10, 10, 90, 10, 10, 10, 10]))
        self.assertEqual(result["state"], "STABLE")
        self.assertEqual(result["baseline_value"], 10)
        self.assertEqual(result["change_value"], 0)

    def test_conflicting_duplicate_dma_is_excluded_and_reported(self):
        observations = series([10] * 8)
        conflicting = dict(observations[-1], value=40)
        observations.append(conflicting)
        result = classify(observations)
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["reason_code"], "INSUFFICIENT_BASELINE")
        self.assertEqual(result["conflict_count"], 1)
        self.assertIn("CONFLICTING_DUPLICATES_EXCLUDED", result["quality_flags"])

    def test_one_period_outlier_is_spike(self):
        result = classify(series([10] * 7 + [50]))
        self.assertEqual(result["state"], "SPIKE")

    def test_spike_that_returns_to_baseline_is_recorded_as_reverted(self):
        values = [10] * 9 + [50, 11]
        latest = LATEST
        observations = []
        start = latest - timedelta(days=7 * (len(values) - 1))
        for index, value in enumerate(values):
            observations.extend(series(
                [value],
            ))
            observations[-1]["date"] = start + timedelta(days=7 * index)
        result = classify(observations)
        self.assertEqual(result["state"], "STABLE")
        self.assertEqual(len(result["reverted_spike_dates"]), 1)

    def test_repeated_annual_peak_can_be_classified_seasonal(self):
        analysis_date = date(2026, 11, 22)
        days = [analysis_date - timedelta(days=7 * offset)
                for offset in range(103, -1, -1)]
        observations = []
        for observed in days:
            week = observed.isocalendar().week
            value = 50 if week == 47 and observed.year in {2025, 2026} else 10
            observations.append({
                "source_id": SOURCE,
                "metric": METRIC,
                "unit": UNIT,
                "date": observed,
                "geography": "DMA-1",
                "value": value,
            })
        result = classify_trend(
            source_id=SOURCE,
            keyword="term",
            metric=METRIC,
            unit=UNIT,
            analysis_date=analysis_date,
            observations=observations,
        )
        self.assertEqual(result["state"], "SEASONAL")
        self.assertEqual(result["seasonal_peak_week"], 47)

    def test_seasonal_history_outside_peak_week_is_not_current_seasonality(self):
        days = [LATEST - timedelta(days=7 * offset)
                for offset in range(104, -1, -1)]
        observations = []
        for observed in days:
            peak = observed.isocalendar().week == 47 and observed.year in {2025, 2026}
            observations.append({
                "source_id": SOURCE,
                "metric": METRIC,
                "unit": UNIT,
                "date": observed,
                "geography": "DMA-1",
                "value": 50 if peak else 10,
            })
        result = classify(observations)

        self.assertEqual(result["state"], "STABLE")
        self.assertIn("SEASONAL_PATTERN", result["labels"])
        self.assertNotIn("SEASONAL", result["labels"])

    def test_insufficient_baseline_does_not_create_a_label(self):
        result = classify(series([20] * 7))
        self.assertEqual((result["status"], result["reason_code"]),
                         ("INSUFFICIENT_DATA", "INSUFFICIENT_BASELINE"))
        self.assertIsNone(result["trend_score"])

    def test_duplicate_dma_observations_are_not_double_weighted(self):
        observations = series([50] * 8)
        duplicate = dict(observations[-1])
        duplicate["geography"] = "DMA-2"
        observations.append(duplicate)
        observations.append(dict(observations[0]))
        result = classify(observations)
        self.assertEqual(result["baseline_value"], 50)
        self.assertEqual(result["duplicate_count"], 1)

    def test_null_values_and_censored_absence_are_not_zero(self):
        observations = series([10] * 8)
        observations[-1]["value"] = None
        result = classify(observations)
        self.assertEqual(result["reason_code"], "INSUFFICIENT_BASELINE")
        self.assertEqual(result["missing_value_count"], 1)

    def test_absence_from_censored_top_list_is_not_a_zero_observation(self):
        values = [20] * 8
        history = [{
            "week": (LATEST - timedelta(days=7 * offset)).isoformat(),
            "mean_relative_interest": value,
            "dma_count": 210,
            "scored_dma_count": 210,
        } for offset, value in enumerate(reversed(values))]
        replay = classify_google_bulk_records([{
            "canonical_keyword": "listed term",
            "google_trends_datasets": {
                SOURCE: {"historical_weekly_scores": history},
            },
        }], observation_week=LATEST, dma_population=210)

        self.assertIn((SOURCE, "listed term"), replay)
        self.assertNotIn((SOURCE, "absent from top list"), replay)
        self.assertEqual(replay[(SOURCE, "listed term")]["observation_count"], 8)


    def test_multiple_platforms_do_not_enter_the_google_cohort(self):
        observations = series([10] * 8)
        for row in observations:
            row["keyword"] = "same keyword"
        youtube_search = series([100] * 8, source="google_trends_youtube_related")
        for row in youtube_search:
            row["keyword"] = "same keyword"
        observations.extend(youtube_search)
        result = classify(observations, keyword="same keyword")
        self.assertEqual(result["state"], "STABLE")
        self.assertEqual(result["source_id"], SOURCE)
        self.assertEqual(result["keyword"], "same keyword")
        self.assertEqual(result["observation_count"], 8)

    def test_google_trends_and_wikimedia_units_are_never_combined(self):
        observations = series([10] * 8)
        for offset in range(8):
            observations.append({
                "source_id": "wikimedia_pageviews_top_per_country",
                "metric": "pageviews",
                "unit": "approx_pageviews_upper_bound",
                "date": LATEST - timedelta(days=7 * offset),
                "geography": "US",
                "value": 1_000_000,
            })
        result = classify(observations)
        self.assertEqual(result["observation_count"], 8)
        self.assertEqual(result["metric"], METRIC)
        self.assertEqual(result["unit"], UNIT)

    def test_daily_pageviews_use_their_own_metric_and_growth_threshold(self):
        observations = []
        for index, value in enumerate([100] * 4 + [130] * 4):
            observations.append({
                "source_id": "wikimedia_pageviews_top_per_country",
                "metric": "pageviews",
                "unit": "approx_pageviews_upper_bound",
                "date": LATEST - timedelta(days=7 - index),
                "geography": "US",
                "value": value,
            })
        result = classify_trend(
            source_id="wikimedia_pageviews_top_per_country",
            keyword="daily pageview example",
            metric="pageviews",
            unit="approx_pageviews_upper_bound",
            analysis_date=LATEST,
            observations=observations,
        )
        self.assertEqual(result["state"], "RISING")
        self.assertEqual(result["change_metric"], "relative_change_ratio")
        self.assertEqual(result["observation_window"]["cadence_days"], 1)
        self.assertNotEqual(result["unit"], UNIT)

    def test_pageview_zero_baseline_is_not_a_growth_ratio(self):
        observations = []
        for index, value in enumerate([0] * 4 + [100] * 4):
            observations.append({
                "source_id": "wikimedia_pageviews_top_per_country",
                "metric": "pageviews",
                "unit": "approx_pageviews_upper_bound",
                "date": LATEST - timedelta(days=7 - index),
                "geography": "US",
                "value": value,
            })
        result = classify_trend(
            source_id="wikimedia_pageviews_top_per_country",
            keyword="zero baseline",
            metric="pageviews",
            unit="approx_pageviews_upper_bound",
            analysis_date=LATEST,
            observations=observations,
        )
        self.assertEqual(result["reason_code"], "ZERO_OR_MISSING_BASELINE")
        self.assertIsNone(result["trend_score"])

    def test_explanation_records_metric_and_comparison_windows(self):
        result = classify(series([20] * 4 + [30] * 4))
        self.assertEqual(result["observation_window"]["cadence_days"], 7)
        self.assertEqual(result["observation_window"]["baseline_start"],
                         (LATEST - timedelta(days=49)).isoformat())
        self.assertEqual(result["observation_window"]["recent_end"], LATEST.isoformat())
        self.assertIn("relative_search_interest (index_0_100)", result["explanation"])

    def test_unavailable_or_cross_metric_observations_do_not_fill_baseline(self):
        observations = series([10] * 7)
        observations.append(series(
            [100], metric="pageviews", unit="approx_pageviews_upper_bound",
        )[0])
        result = classify(observations)
        self.assertEqual(result["reason_code"], "INSUFFICIENT_BASELINE")

    def test_null_score_dma_does_not_inflate_geographic_coverage(self):
        records = [{
            "canonical_keyword": "term",
            "google_trends_datasets": {
                SOURCE: {
                    "historical_weekly_scores": [{
                        "week": (LATEST - timedelta(days=7 * offset)).isoformat(),
                        "mean_relative_interest": 20,
                        "dma_count": 210,
                        "scored_dma_count": 8,
                    } for offset in range(7, -1, -1)],
                },
            },
        }]
        result = classify_google_bulk_records(
            records, observation_week=LATEST, dma_population=210,
        )[(SOURCE, "term")]
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["reason_code"], "INSUFFICIENT_GEOGRAPHIC_COVERAGE")
        self.assertAlmostEqual(result["median_geographic_coverage"], 8 / 210)
        self.assertIn("LOW_GEOGRAPHIC_COVERAGE", result["quality_flags"])

    def test_bigquery_compaction_conflicts_are_visible_in_analysis(self):
        history = [{
            "week": (LATEST - timedelta(days=7 * offset)).isoformat(),
            "mean_relative_interest": 20,
            "dma_count": 180,
            "scored_dma_count": 180,
            "duplicate_rows": 2 if offset == 0 else 0,
            "conflicting_dma_observations": 1 if offset == 0 else 0,
        } for offset in range(7, -1, -1)]
        replay = classify_google_bulk_records([{
            "canonical_keyword": "term",
            "google_trends_datasets": {SOURCE: {"historical_weekly_scores": history}},
        }], observation_week=LATEST, dma_population=210)

        result = replay[(SOURCE, "term")]
        self.assertEqual(result["state"], "STABLE")
        self.assertEqual(result["duplicate_count"], 2)
        self.assertEqual(result["conflict_count"], 1)
        self.assertIn("PROVIDER_DUPLICATE_ROWS_COMPACTED", result["quality_flags"])
        self.assertIn("CONFLICTING_DMA_METRICS_EXCLUDED", result["quality_flags"])

    def test_unknown_source_metric_is_not_given_a_generic_score(self):
        result = classify_trend(
            source_id="bing_webmaster_site_impressions",
            keyword="term",
            metric="impressions",
            unit="count",
            analysis_date=LATEST,
            observations=[],
        )
        self.assertEqual(result["reason_code"], "UNSUPPORTED_SOURCE_METRIC")
        self.assertIsNone(result["trend_score"])

    def test_bulk_replay_separates_popularity_and_momentum(self):
        records = []
        for keyword, values in (("popular", [90] * 8),
                                ("rising", [10] * 4 + [25] * 4)):
            history = []
            start = LATEST - timedelta(days=7 * (len(values) - 1))
            for index, value in enumerate(values):
                history.append({
                    "week": (start + timedelta(days=7 * index)).isoformat(),
                    "mean_relative_interest": value,
                    "dma_count": 210,
                    "scored_dma_count": 210,
                })
            records.append({
                "canonical_keyword": keyword,
                "google_trends_datasets": {
                    SOURCE: {"historical_weekly_scores": history},
                },
            })

        replay = classify_google_bulk_records(
            records, observation_week=LATEST, dma_population=210,
        )

        popular = replay[(SOURCE, "popular")]
        rising = replay[(SOURCE, "rising")]
        self.assertEqual(popular["state"], "STABLE")
        self.assertEqual(popular["trend_score"], 50)
        self.assertEqual(rising["state"], "RISING")
        self.assertGreater(rising["trend_score"], popular["trend_score"])
        self.assertEqual(rising["median_geographic_coverage"], 1)
        self.assertTrue(all(item["product_opportunity_score"] is None
                            for item in replay.values()))

    def test_current_hot_score_does_not_require_historical_trend_baseline(self):
        cohort = []
        values = [("candidate", 95), *[(f"peer {index}", index * 10)
                                       for index in range(1, 9)]]
        for keyword, value in values:
            cohort.append({
                "source_id": SOURCE,
                "metric": METRIC,
                "unit": UNIT,
                "date": LATEST,
                "geography": "CURRENT_DMA_AGGREGATE",
                "geography_count": 100,
                "keyword": keyword,
                "value": value,
            })
        result = classify_trend(
            source_id=SOURCE,
            keyword="candidate",
            metric=METRIC,
            unit=UNIT,
            analysis_date=LATEST,
            observations=[cohort[0]],
            cohort_observations=cohort,
            top_list_censored=True,
            geography_population_size=100,
        )
        self.assertEqual(result["status"], "INSUFFICIENT_DATA")
        self.assertEqual(result["reason_code"], "INSUFFICIENT_BASELINE")
        self.assertEqual(result["state"], None)
        self.assertIsNone(result["trend_score"])
        self.assertEqual(result["hot_status"], "HOT")
        self.assertEqual(result["computed_hot_score"], 94.44)
        self.assertIn("HOT", result["labels"])
        self.assertIn("top-list membership", result["explanation"])

    def test_google_provider_rising_is_not_computed_historical_rising(self):
        history = [{
            "week": LATEST.isoformat(),
            "mean_relative_interest": 44,
            "scored_dma_count": 210,
            "ranked_dma_count": 205,
            "best_provider_rank": 1,
            "worst_provider_rank": 20,
            "percent_gain_dma_count": 205,
            "min_provider_percent_gain": 250,
            "max_provider_percent_gain": 900,
        }]
        replay = classify_google_bulk_records([{
            "canonical_keyword": "provider rising term",
            "google_trends_datasets": {
                "google_trends_top_rising_terms": {
                    "refresh_date": "2026-12-05",
                    "historical_weekly_scores": history,
                },
            },
        }], observation_week=LATEST, dma_population=210)
        result = replay[("google_trends_top_rising_terms", "provider rising term")]
        self.assertEqual(result["reason_code"], "INSUFFICIENT_BASELINE")
        self.assertIsNone(result["trend_score"])
        self.assertEqual(result["provider_evidence"]["provider_label"],
                         "PROVIDER_REPORTED_RISING")
        self.assertEqual(result["provider_evidence"]["provider_rank_min"], 1)
        self.assertEqual(result["provider_evidence"]["provider_percent_gain_max"], 900)


if __name__ == "__main__":
    unittest.main()
