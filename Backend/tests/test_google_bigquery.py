"""BigQuery contract tests use synthetic responses and never contact providers."""

import json
import unittest
from datetime import date

from app.sources.google_trends.bigquery import (
    MAX_BYTES_BILLED_PER_QUERY,
    BigQueryError,
    BigQueryPublicTrendsAdapter,
    _snapshot_sql,
)


class BigQueryQueryTests(unittest.TestCase):
    def test_snapshot_query_prunes_both_refresh_partitions(self):
        sql = _snapshot_sql(date(2026, 12, 4))
        self.assertEqual(sql.count("WHERE refresh_date = DATE '2026-12-04'"), 2)
        self.assertIn("MAX(week) OVER (PARTITION BY source_id)", sql)
        self.assertIn("COUNT(DISTINCT score)", sql)
        self.assertIn("mean_relative_interest", sql)
        self.assertIn("current_dma_json", sql)
        self.assertNotIn("SUM(percent_gain)", sql)

    def test_snapshot_query_rejects_string_dates(self):
        with self.assertRaises(ValueError):
            _snapshot_sql("2026-12-04")

    def test_adapter_rejects_project_path_injection_and_unbounded_timeout(self):
        for project_id, timeout in (("valid-project-123", 121),
                                    ("valid-project/../../evil", 60)):
            with self.subTest(project_id=project_id, timeout=timeout):
                with self.assertRaises(ValueError):
                    BigQueryPublicTrendsAdapter(project_id, object(),
                                                timeout_seconds=timeout)

    def test_query_request_has_partition_pruning_cost_guard(self):
        self.assertEqual(MAX_BYTES_BILLED_PER_QUERY, 1_000_000_000)

    def test_decode_preserves_nulls_and_duplicate_conflicts(self):
        row = {
            "source_id": "google_trends_top_rising_terms",
            "refresh_date": "2026-12-04",
            "term": "tea",
            "week": "2026-11-29",
            "latest_week": "2026-11-29",
            "dma_count": "2",
            "provider_row_count": "3",
            "scored_dma_count": "0",
            "ranked_dma_count": "2",
            "mean_relative_interest": None,
            "min_relative_interest": None,
            "max_relative_interest": None,
            "mean_provider_rank": "4.5",
            "best_provider_rank": "2",
            "worst_provider_rank": "7",
            "percent_gain_dma_count": "1",
            "min_provider_percent_gain": "35",
            "max_provider_percent_gain": "35",
            "duplicate_rows": "1",
            "conflicting_dma_observations": "1",
            "current_dma_json": json.dumps([{
                "dma_id": 1,
                "dma_name": "Example DMA",
                "score": None,
                "rank": 2,
                "percent_gain": 35,
                "provider_rows": 2,
                "conflicting_duplicate": True,
            }]),
        }
        result = BigQueryPublicTrendsAdapter._decode_weekly_row(row)
        self.assertIsNone(result["mean_relative_interest"])
        self.assertIsNone(result["current_dma_rows"][0]["score"])
        self.assertEqual(result["current_dma_rows"][0]["percent_gain"], 35)
        self.assertEqual(result["duplicate_rows"], 1)
        self.assertEqual(result["conflicting_dma_observations"], 1)

    def test_decode_rejects_malformed_rows(self):
        with self.assertRaises(BigQueryError):
            BigQueryPublicTrendsAdapter._decode_weekly_row({})

    def test_decode_accepts_null_dma_json_for_historical_weeks(self):
        row = {
            "source_id": "google_trends_top_terms",
            "refresh_date": "2026-12-04",
            "term": "tea",
            "week": "2026-11-22",
            "latest_week": "2026-11-29",
            "dma_count": "0",
            "provider_row_count": "0",
            "scored_dma_count": "0",
            "ranked_dma_count": "0",
            "mean_relative_interest": None,
            "min_relative_interest": None,
            "max_relative_interest": None,
            "mean_provider_rank": None,
            "best_provider_rank": None,
            "worst_provider_rank": None,
            "percent_gain_dma_count": "0",
            "min_provider_percent_gain": None,
            "max_provider_percent_gain": None,
            "duplicate_rows": "0",
            "conflicting_dma_observations": "0",
            "current_dma_json": "null",
        }

        result = BigQueryPublicTrendsAdapter._decode_weekly_row(row)

        self.assertEqual(result["current_dma_rows"], ())
        self.assertIsNone(result["mean_relative_interest"])


if __name__ == "__main__":
    unittest.main()
