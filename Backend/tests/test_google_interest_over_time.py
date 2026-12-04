"""Focused contracts for Google's historical normalized-interest adapter."""

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone

import httpx

from app.sources.google_trends.interest_over_time import (
    DATA_TYPE,
    DATE_RANGE,
    GEO,
    METRIC,
    UNIT,
    GoogleTrendsInterestClient,
    InterestObservation,
    build_interest_baseline,
    build_interest_params,
    parse_interest_over_time,
    persist_interest_batch,
)

NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def _payload(queries, series):
    rows = []
    for index, values in enumerate(zip(*series)):
        stamp = int((NOW - timedelta(days=(len(series[0]) - index - 1) * 7)).timestamp())
        rows.append({"timestamp": stamp, "values": [
            {"query": query, "value": value, "extracted_value": value}
            for query, value in zip(queries, values)
        ]})
    return {"search_metadata": {"status": "Success"},
            "interest_over_time": {"timeline_data": rows}}


class GoogleInterestOverTimeTests(unittest.TestCase):
    def test_request_is_us_trailing_year_and_batches_at_most_five(self):
        params = build_interest_params(["robot vacuum", "water bottle"])
        self.assertEqual(params, {"engine": "google_trends", "data_type": DATA_TYPE,
                                  "q": "robot vacuum,water bottle", "geo": GEO,
                                  "date": DATE_RANGE})
        with self.assertRaises(ValueError):
            build_interest_params(["x"] * 6)
        with self.assertRaises(ValueError):
            build_interest_params(["Robot Vacuum", "robot vacuum"])

    def test_parser_keeps_provider_zero_and_does_not_turn_missing_into_zero(self):
        payload = _payload(["robot vacuum", "water bottle"], [[0, 4], [10, 20]])
        payload["interest_over_time"]["timeline_data"][0]["values"].pop()
        parsed = parse_interest_over_time(payload, queries=["robot vacuum", "water bottle"],
                                          fetched_at=NOW)
        self.assertEqual(parsed["observations"]["robot vacuum"][0].index, 0)
        self.assertEqual(len(parsed["observations"]["water bottle"]), 1)
        self.assertEqual(parsed["source_id"], "google_web_serp")
        self.assertEqual(parsed["provider_id"], "serpapi_google_trends_interest_over_time")
        self.assertEqual((parsed["engine"], parsed["data_type"], parsed["geo"],
                          parsed["date_range"]),
                         ("google_trends", "TIMESERIES", "US", "today 12-m"))

    def test_success_response_without_timeline_remains_unavailable_not_zero(self):
        payload = {"search_metadata": {"status": "Success"}}
        parsed = parse_interest_over_time(payload, queries=["robot vacuum"], fetched_at=NOW)
        self.assertEqual(parsed["timeline_status"], "UNAVAILABLE")
        self.assertEqual(parsed["observations"]["robot vacuum"], ())

        class Session:
            def upsert_observations(self, rows):
                self.observations = list(rows)

            def upsert_results(self, rows):
                self.results = list(rows)

        session = Session()
        result = persist_interest_batch(session, {"robot vacuum": "candidate-id"}, parsed)
        self.assertEqual(result["observations"], 0)
        self.assertEqual(session.results[0][3:6],
                         ("INSUFFICIENT_BASELINE", "TIMELINE_UNAVAILABLE", None))

    def test_provider_partial_error_preserves_observations_but_withholds_baseline(self):
        payload = _payload(["robot vacuum"], [[10, 10, 10, 10, 20, 20, 20, 20]])
        payload["error"] = "provider detail is intentionally not surfaced"
        parsed = parse_interest_over_time(payload, queries=["robot vacuum"], fetched_at=NOW)
        self.assertTrue(parsed["provider_error_present"])

        class Session:
            def upsert_observations(self, rows):
                self.observations = list(rows)

            def upsert_results(self, rows):
                self.results = list(rows)

        session = Session()
        counts = persist_interest_batch(session, {"robot vacuum": "candidate-id"}, parsed)
        self.assertEqual(counts["observations"], 8)
        self.assertEqual(session.observations[0][11], "PARTIAL")
        self.assertEqual(session.results[0][3:6],
                         ("INSUFFICIENT_BASELINE", "PROVIDER_PARTIAL_ERROR", None))

    def test_baseline_is_per_query_and_requires_nonzero_comparable_support(self):
        observations = [InterestObservation("x", NOW - timedelta(days=7 * (7 - i)), value)
                        for i, value in enumerate([10, 10, 10, 10, 20, 20, 20, 20])]
        result = build_interest_baseline("keyword-id", observations)
        self.assertEqual(result["status"], "AVAILABLE")
        self.assertEqual(result["value"], 100)
        self.assertEqual(result["metric"], METRIC)
        self.assertEqual(result["source_scope"]["provider_unit"], UNIT)
        self.assertEqual(result["source_scope"]["comparison"], "per_query_adjacent_mean")
        insufficient = build_interest_baseline("keyword-id", observations[:7])
        self.assertEqual(insufficient["status"], "INSUFFICIENT_BASELINE")
        zero = [InterestObservation("x", NOW - timedelta(days=7 * (7 - i)), value)
                for i, value in enumerate([0, 0, 0, 0, 20, 20, 20, 20])]
        self.assertEqual(build_interest_baseline("keyword-id", zero)["reason_code"],
                         "ZERO_BASELINE")

    def test_duplicate_timestamp_and_invalid_provider_values_are_rejected(self):
        payload = _payload(["robot vacuum"], [[2, 3]])
        payload["interest_over_time"]["timeline_data"].append(
            payload["interest_over_time"]["timeline_data"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse_interest_over_time(payload, queries=["robot vacuum"], fetched_at=NOW)
        payload = _payload(["robot vacuum"], [[101]])
        with self.assertRaisesRegex(ValueError, "normalized index"):
            parse_interest_over_time(payload, queries=["robot vacuum"], fetched_at=NOW)
        payload = _payload(["robot vacuum"], [[25]])
        payload["interest_over_time"]["timeline_data"][0]["timestamp"] = str(
            payload["interest_over_time"]["timeline_data"][0]["timestamp"]
        )
        parsed = parse_interest_over_time(payload, queries=["robot vacuum"], fetched_at=NOW)
        self.assertEqual(parsed["observations"]["robot vacuum"][0].index, 25)

    def test_offline_client_sends_fixed_params_and_parses_response(self):
        queries = ["robot vacuum"]
        body = json.dumps(_payload(queries, [[0, 10]])).encode()
        observed = {}

        def handler(request):
            observed.update(dict(request.url.params))
            observed["accept_encoding"] = request.headers.get("accept-encoding")
            return httpx.Response(200, headers={"Content-Type": "application/json"},
                                  content=body)

        async def run():
            client = GoogleTrendsInterestClient.offline_fixture(
                "fixture-serpapi-key", transport=httpx.MockTransport(handler),
            )
            try:
                return await client.fetch(queries, fetched_at=NOW)
            finally:
                await client.aclose()

        result = asyncio.run(run())
        self.assertEqual(observed["engine"], "google_trends")
        self.assertEqual(observed["data_type"], "TIMESERIES")
        self.assertEqual(observed["geo"], "US")
        self.assertEqual(observed["date"], "today 12-m")
        self.assertEqual(observed["api_key"], "fixture-serpapi-key")
        self.assertEqual(observed["accept_encoding"], "identity")
        self.assertEqual([row.index for row in result["observations"]["robot vacuum"]], [0, 10])

    def test_persistence_keeps_timeline_metric_separate_and_records_algorithm_result(self):
        queries = ["robot vacuum"]
        values = [[10, 10, 10, 10, 20, 20, 20, 20]]
        parsed = parse_interest_over_time(_payload(queries, values), queries=queries,
                                          fetched_at=NOW)

        class Session:
            def upsert_observations(self, rows):
                self.observations = list(rows)

            def upsert_results(self, rows):
                self.results = list(rows)

        session = Session()
        counts = persist_interest_batch(session, {"robot vacuum": "candidate-id"}, parsed)
        self.assertEqual(counts, {"observations": 8, "results": 1,
                                  "available": 1, "insufficient": 0})
        self.assertEqual(session.observations[0][6:9],
                         ("google_trends_interest_index", "normalized_index_0_100", "OBSERVED"))
        row = session.results[0]
        self.assertEqual(row[1:4], ("google-trends-interest-baseline", "1.0.0", "AVAILABLE"))
        self.assertEqual(row[5:8], (100, "google_trends_interest_index",
                                    "percent_change_vs_previous_4_points"))


if __name__ == "__main__":
    unittest.main()
