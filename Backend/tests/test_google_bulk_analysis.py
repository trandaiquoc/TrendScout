"""Collection orchestration summarizes saved BigQuery trend results."""

import unittest

from app.collections.service import _google_bulk_analysis_summary


class GoogleBulkAnalysisSummaryTests(unittest.TestCase):
    def test_summary_uses_google_results_and_keeps_insufficient_data_visible(self):
        summary = _google_bulk_analysis_summary([
            {"trend_analyses": [
                {"source_id": "google_trends_top_terms", "status": "COMPLETED",
                 "state": "RISING", "algorithm_id": "source-trend-state",
                 "algorithm_version": "4"},
                {"source_id": "google_trends_top_rising_terms",
                 "status": "INSUFFICIENT_DATA",
                 "reason_code": "INSUFFICIENT_GEOGRAPHIC_COVERAGE"},
                {"source_id": "wikimedia_pageviews_top_per_country",
                 "status": "COMPLETED", "state": "HOT"},
            ]},
        ])

        self.assertEqual(summary["analysis_status"], "PARTIAL")
        self.assertEqual(summary["executed_keywords"], 1)
        self.assertEqual(summary["insufficient_keywords"], 1)
        self.assertEqual(summary["state_counts"], {"RISING": 1})
        self.assertEqual(summary["algorithm_versions"], [{
            "algorithm_id": "source-trend-state", "algorithm_version": "4",
        }])

    def test_cache_only_does_not_claim_a_new_analysis(self):
        self.assertEqual(
            _google_bulk_analysis_summary([], cache_only=True)["analysis_status"],
            "CACHE_ONLY",
        )

    def test_missing_saved_trend_results_are_not_reported_as_success(self):
        summary = _google_bulk_analysis_summary([{"trend_analyses": []}])
        self.assertEqual(summary["analysis_status"], "NO_COMPATIBLE_SOURCE_INPUT")
        self.assertEqual(summary["executed_keywords"], 0)


if __name__ == "__main__":
    unittest.main()
