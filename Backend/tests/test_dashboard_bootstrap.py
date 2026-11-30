"""Dashboard bootstrap reads its datasets through one SQLite-backed request."""

import asyncio
import json
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from app.api import analytics, collections, dashboard, datasets, research
from app.collections.store import CollectionStore
from app.main import (
    _algorithm_results_projection_request,
    _default_dashboard_bootstrap_request,
    _default_research_bootstrap_request,
    _default_run_history_projection_request,
    _is_vercel_shared_live_request,
    _vercel_collection_read_composition_required,
)


class DashboardBootstrapTests(unittest.TestCase):
    def test_dashboard_dataset_projection_reuses_analytics_snapshot_totals(self):
        payload = {
            "latest_dataset": {
                "dataset_id": "dataset-1", "status": "PARTIAL",
                "source_manifest": [{"source_id": "google_web_serp"}],
                "retained_keyword_count": 10,
                "quality_flags": [], "created_at": "2026-11-30T00:00:00+00:00",
            },
            "keyword_totals": {"unique": 12},
        }

        result = dashboard.dashboard_dataset_projection(payload)

        self.assertEqual(result["sources"], ["google_web_serp"])
        self.assertEqual(result["snapshot_retained_keyword_count"], 10)
        self.assertEqual(result["retained_keyword_count"], 12)
        self.assertEqual(result["ledger_coverage_status"], "MIXED_OR_UNKNOWN")
        self.assertIn("PRIOR_LEDGER_COVERAGE_UNKNOWN", result["quality_flags"])
        self.assertEqual(result["coverage_status"], "PARTIAL")
        self.assertEqual(result["restoration_status"], "CACHED")

    def test_postgres_dashboard_reuses_analytics_read_instead_of_reading_dataset_twice(self):
        service = SimpleNamespace(store=SimpleNamespace(search_dashboard_keywords=lambda **_filters: {}))
        analytics_payload = {
            "latest_dataset": {
                "dataset_id": "dataset-1", "status": "SUCCESS",
                "source_manifest": [{"source_id": "google_web_serp"}],
                "retained_keyword_count": 1, "quality_flags": [],
                "created_at": "2026-11-30T00:00:00+00:00",
            },
            "keyword_totals": {"unique": 1},
        }
        request = SimpleNamespace(state=SimpleNamespace(collection_service=service))

        with (
            patch.object(dashboard, "latest_dataset", side_effect=AssertionError),
            patch.object(dashboard, "analytics_overview", return_value=analytics_payload),
            patch.object(dashboard, "latest_dashboard_keywords", return_value={
                "items": [], "total": None, "limit": 20, "offset": 0, "next_offset": None,
            }) as read_keywords,
        ):
            result = asyncio.run(dashboard.dashboard_bootstrap(
                request, q="", state="all", classification="all", evidence="all",
                topic_category_id="", collection_ids=[], source="", sort="recent",
                date_from=None, date_to=None, limit=20, offset=0,
                include_algorithm_results=False,
            ))

        self.assertEqual(result["item"]["dataset_id"], "dataset-1")
        self.assertEqual(result["item"]["sources"], ["google_web_serp"])
        self.assertEqual(result["item"]["retained_keyword_count"], 1)
        self.assertEqual(result["keywords"]["total"], 1)
        self.assertTrue(read_keywords.call_args.kwargs["dashboard_unfiltered"])

    def test_dashboard_keyword_read_uses_narrow_store_projection_when_available(self):
        captured = {}

        class Store:
            def search_dashboard_keywords(self, **filters):
                captured.update(filters)
                return {"items": [], "total": 0, "limit": filters["limit"], "offset": filters["offset"]}

            def search_keywords(self, **_filters):
                raise AssertionError("Dashboard should avoid loading the full keyword detail projection")

        service = SimpleNamespace(store=Store())
        request = SimpleNamespace()
        filters = {
            "q": "storm", "state": "all", "classification": "all", "evidence": "all",
            "evidence_source": "", "topic_category_id": "", "collection_ids": [],
            "source": "", "sort": "recent", "date_from": "", "date_to": "",
            "limit": 20, "offset": 0, "dashboard_unfiltered": True,
        }
        with patch.object(datasets, "_service", return_value=service):
            result = datasets.latest_dashboard_keywords(request, **filters)

        self.assertEqual(result["state"], "all")
        self.assertEqual(captured["query"], "storm")
        self.assertEqual(captured["limit"], 20)
        self.assertFalse(captured["include_total"])
        self.assertNotIn("include_algorithm_results", captured)

    def test_default_dashboard_refresh_does_not_deepcopy_unreturned_read_model_sections(self):
        class Uncopiable:
            def __deepcopy__(self, memo):
                raise AssertionError("unreturned Collection projection was copied")

        item = {"created_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}
        keywords = {"items": [], "total": 0}
        payload = {
            "item": item,
            "analytics": {"last_successful_fetch": None},
            "keywords": keywords,
            "collections": Uncopiable(),
            "algorithm_results": Uncopiable(),
            "research": Uncopiable(),
        }

        result = dashboard._refresh_projection_ages(payload)

        self.assertEqual(set(result), {"item", "analytics", "keywords"})
        self.assertIsNot(result["item"], item)
        self.assertIs(result["keywords"], keywords)
        self.assertNotIn("age_seconds", item)
        self.assertGreaterEqual(result["item"]["age_seconds"], 299)

    def test_analytics_store_projects_saved_classifications_by_category(self):
        with TemporaryDirectory() as directory:
            store = CollectionStore(Path(directory) / "dashboard.sqlite")
            with store.connect() as db:
                for identifier, topic in (("kw-a", "fashion.clothing"),
                                          ("kw-b", "fashion.clothing"),
                                          ("kw-c", "technology.ai")):
                    db.execute("""INSERT INTO keywords(id,keyword,normalized,source,project,
                        observed_at,data_mode,evidence,context,eligible) VALUES(?,?,?,?,?,?,?,?,?,1)""",
                        (identifier, identifier, identifier, "fixture", "", "2026-11-27",
                         "LIVE", "{}", ""))
                    db.execute("""INSERT INTO classification_results(keyword_id,entity_type,
                        topic_category_ids,subcategory_ids,classification_status,confidence_level,
                        classification_method,classification_version,taxonomy_version,review_status,
                        classified_at) VALUES(?, 'concept', ?, ?, 'CLASSIFIED', 'MEDIUM',
                        'FIXTURE', '1', 'topics-v1.5', 'UNREVIEWED', '2026-11-27')""",
                        (identifier, f'["{topic}"]', f'["{topic}"]'))

            result = store.analytics_overview_inputs()["industry_distribution"]
            dashboard_inputs = store.analytics_overview_inputs(include_analysis_details=False)

        self.assertEqual(result, [
            {"category_id": "fashion.clothing", "keywords": 2},
            {"category_id": "technology.ai", "keywords": 1},
        ])
        self.assertEqual(dashboard_inputs["industry_distribution"], result)
        self.assertEqual(dashboard_inputs["algorithm_rows"], [])
        self.assertEqual(dashboard_inputs["observations"], [])
        self.assertEqual(dashboard_inputs["top"], [])
        self.assertIsNone(dashboard_inputs["membership_count"])

    def test_industry_distribution_resolves_labels_and_omits_unknown_ids(self):
        self.assertEqual(analytics._industry_distribution([
            {"category_id": "fashion.clothing", "keywords": 7},
            {"category_id": "removed-category", "keywords": 4},
        ]), [{
            "category_id": "fashion.clothing",
            "name": "Clothing",
            "parent_id": "fashion",
            "keywords": 7,
        }])

    def test_dashboard_analytics_projection_marks_full_analysis_for_lazy_loading(self):
        class Uncopiable:
            def __deepcopy__(self, memo):
                raise AssertionError("discarded Analytics detail was copied")

        full_history = Uncopiable()
        summary = analytics.dashboard_analytics_projection({
            "algorithm_distribution": [{"algorithm_id": "growth-ratio"}],
            "source_operations": [{"dataset_id": "dataset-1"}],
            "observations_over_time": [{"observation_date": "2026-11-27"}],
            "top_observed": [{"keyword": "example"}],
            "keyword_totals": {"unique": 3},
            "full_history": full_history,
        })

        self.assertEqual(summary["view"], "dashboard")
        self.assertEqual(summary["keyword_totals"], {"unique": 3})
        self.assertEqual(summary["algorithm_distribution"], [])
        self.assertEqual(summary["source_operations"], [])
        self.assertEqual(summary["observations_over_time"], [])
        self.assertEqual(summary["top_observed"], [])
        self.assertIs(summary["full_history"], full_history)

    def test_refresh_analytics_projection_copies_only_the_mutated_fetch_record(self):
        class Uncopiable:
            def __deepcopy__(self, memo):
                raise AssertionError("unmodified Analytics detail was copied")

        fetch = {"created_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()}
        analytics_payload = {
            "last_successful_fetch": fetch,
            "observations_over_time": Uncopiable(),
        }

        refreshed = analytics.refresh_analytics_projection_ages(analytics_payload)

        self.assertIsNot(refreshed, analytics_payload)
        self.assertIsNot(refreshed["last_successful_fetch"], fetch)
        self.assertIs(refreshed["observations_over_time"], analytics_payload["observations_over_time"])
        self.assertNotIn("age_seconds", fetch)
        self.assertGreaterEqual(refreshed["last_successful_fetch"]["age_seconds"], 299)

    def test_dashboard_summary_queries_only_the_persisted_overview_fields(self):
        with TemporaryDirectory() as directory:
            store = CollectionStore(Path(directory) / "dashboard-summary.sqlite")
            request = SimpleNamespace(
                state=SimpleNamespace(collection_service=SimpleNamespace(store=store)),
                app=SimpleNamespace(state=SimpleNamespace(
                    public_fetch_enabled=False,
                    public_fetch_source_ids=(),
                )),
            )

            summary = analytics.overview(request, summary_only=True)
            full = analytics.overview(request)

        self.assertEqual(summary["view"], "dashboard")
        self.assertEqual(summary["keyword_totals"], full["keyword_totals"])
        self.assertEqual(summary["source_volume"], full["source_volume"])
        self.assertEqual(summary["industry_distribution"], full["industry_distribution"])
        self.assertEqual(summary["algorithm_distribution"], [])
        self.assertEqual(summary["observations_over_time"], [])
        self.assertEqual(summary["source_operations"], [])
        self.assertEqual(summary["top_observed"], [])

    def test_bootstrap_combines_latest_dataset_analytics_and_first_keyword_page(self):
        request = SimpleNamespace(state=SimpleNamespace())
        dataset = {"item": {"dataset_id": "dataset-1"}}
        analytics = {"keyword_totals": {"unique": 12}}
        keywords = {"items": [{"id": "keyword-1"}], "total": 12, "next_offset": 20}

        with (
            patch.object(dashboard, "latest_dataset", return_value=dataset) as read_dataset,
            patch.object(dashboard, "analytics_overview", return_value=analytics) as read_analytics,
            patch.object(dashboard, "latest_dashboard_keywords", return_value=keywords) as read_keywords,
        ):
            result = asyncio.run(dashboard.dashboard_bootstrap(
                request,
                q="",
                state="all",
                classification="all",
                evidence="all",
                topic_category_id="",
                collection_ids=[],
                source="",
                sort="recent",
                date_from=None,
                date_to=None,
                limit=20,
                offset=0,
                include_algorithm_results=False,
            ))

        self.assertEqual(result, {
            "item": dataset["item"],
            "analytics": analytics,
            "keywords": dashboard.dashboard_keyword_projection(keywords),
            "new_keywords": {
                "items": [], "total": None, "window_days": 7,
                "legacy_rows_excluded": True, "available": False,
            },
        })
        read_dataset.assert_called_once_with(request)
        read_analytics.assert_called_once_with(request, summary_only=True)
        read_keywords.assert_called_once_with(
            request,
            q="",
            state="all",
            classification="all",
            evidence="all",
            topic_category_id="",
            collection_ids=[],
            source="",
            sort="recent",
            date_from=None,
            date_to=None,
            limit=20,
            offset=0,
            include_algorithm_results=False,
            dashboard_unfiltered=True,
        )

    def test_bootstrap_reads_independent_persisted_projections_concurrently(self):
        request = SimpleNamespace(state=SimpleNamespace())
        barrier = threading.Barrier(3)

        def concurrent_result(value):
            barrier.wait(timeout=2)
            return value

        with (
            patch.object(dashboard, "latest_dataset",
                         side_effect=lambda *_args, **_kwargs: concurrent_result({"item": None})),
            patch.object(dashboard, "analytics_overview",
                         side_effect=lambda *_args, **_kwargs: concurrent_result({"view": "dashboard"})),
            patch.object(dashboard, "latest_dashboard_keywords",
                         side_effect=lambda *_args, **_kwargs: concurrent_result({"items": []})),
        ):
            result = asyncio.run(dashboard.dashboard_bootstrap(request))

        self.assertEqual(result, {
            "item": None,
            "analytics": {"view": "dashboard"},
            "keywords": {"items": []},
            "new_keywords": {
                "items": [], "total": None, "window_days": 7,
                "legacy_rows_excluded": True, "available": False,
            },
        })

    def test_bootstrap_reads_new_keywords_concurrently_with_dashboard_projections(self):
        barrier = threading.Barrier(3)
        analytics_payload = {
            "latest_dataset": {
                "dataset_id": "dataset-1", "status": "SUCCESS",
                "source_manifest": [], "retained_keyword_count": 2,
                "quality_flags": [], "created_at": "2026-11-30T00:00:00+00:00",
            },
            "keyword_totals": {"unique": 2},
        }

        def concurrent_result(value):
            barrier.wait(timeout=2)
            return value

        service = SimpleNamespace(store=SimpleNamespace(
            search_dashboard_keywords=lambda **_filters: {},
            dashboard_new_keywords=lambda **_filters: concurrent_result({
                "items": [{"id": "new-1", "keyword": "new keyword", "source": "fixture",
                           "first_saved_at": "2026-11-30T00:00:00+00:00"}],
                "total": 1,
            }),
        ))
        request = SimpleNamespace(state=SimpleNamespace(collection_service=service))

        with (
            patch.object(dashboard, "analytics_overview",
                         side_effect=lambda *_args, **_kwargs: concurrent_result(analytics_payload)),
            patch.object(dashboard, "latest_dashboard_keywords",
                         side_effect=lambda *_args, **_kwargs: concurrent_result({
                             "items": [], "total": None, "limit": 20, "offset": 0,
                             "next_offset": None,
                         })),
        ):
            result = asyncio.run(dashboard.dashboard_bootstrap(
                request, q="", state="all", classification="all", evidence="all",
                topic_category_id="", collection_ids=[], source="", sort="recent",
                date_from=None, date_to=None, limit=20, offset=0,
                include_algorithm_results=False,
            ))

        self.assertEqual(result["item"]["dataset_id"], "dataset-1")
        self.assertEqual(result["keywords"]["total"], 2)
        self.assertEqual(result["new_keywords"]["total"], 1)
        self.assertEqual(result["new_keywords"]["items"][0]["keyword"], "new keyword")

    def test_bootstrap_uses_provider_free_collection_read_composition(self):
        settings = SimpleNamespace(
            environment_profile="vercel",
            vercel_shared_live_enabled=True,
        )
        self.assertTrue(_is_vercel_shared_live_request(
            settings,
            "GET",
            "/api/v1/dashboard/bootstrap",
            enabled=True,
        ))
        self.assertTrue(_vercel_collection_read_composition_required(
            "GET", "/api/v1/dashboard/bootstrap",
        ))
        self.assertTrue(_is_vercel_shared_live_request(
            settings, "GET", "/api/v1/algorithms/results", enabled=True,
        ))
        self.assertTrue(_vercel_collection_read_composition_required(
            "GET", "/api/v1/algorithms/results",
        ))
        self.assertTrue(_vercel_collection_read_composition_required(
            "GET", "/api/v1/analytics/overview",
        ))

    def test_dashboard_projection_reuses_the_snapshot_summary_query(self):
        summary = {
            "dataset_id": "dataset-1",
            "source_manifest": [{"source_input_digest": "a" * 64}],
        }
        keyword_rows = [{"id": f"kw-{index}"} for index in range(25)]
        keyword_page = {
            "items": keyword_rows, "total": 22, "limit": 25, "offset": 0,
        }
        service = SimpleNamespace(store=SimpleNamespace(
            latest_dataset=lambda: self.fail("the supplied summary should be reused"),
        ))

        def public_latest(request):
            self.assertIs(request.state.latest_dataset_summary, summary)
            return {"item": {"dataset_id": summary["dataset_id"]}}

        with (
            patch.object(dashboard, "latest_dataset", side_effect=public_latest),
            patch.object(dashboard, "analytics_overview", return_value={}),
            patch.object(dashboard, "latest_keywords_for_service", return_value=keyword_page) as read_keywords,
            patch.object(dashboard, "collection_workbench_for_service", return_value={}) as read_collections,
            patch.object(dashboard, "build_local_run_history_projection", return_value={
                "items": [], "has_more": False, "limit": 20,
            }) as read_runs,
            patch.object(dashboard, "research_bootstrap_for_service", return_value={
                "keywords": {"items": keyword_rows}, "research": {"items": []},
            }) as read_research,
            patch("app.api.algorithms.algorithm_results_for_service", return_value={
                "summary": [], "items": [], "limit": 100,
            }) as read_algorithms,
        ):
            result = dashboard.build_default_dashboard_bootstrap(
                service, available_sources=(), latest_summary=summary,
            )

        self.assertEqual(result["item"], {"dataset_id": "dataset-1"})
        self.assertEqual(result["new_keywords"], {
            "items": [], "total": None, "window_days": 7,
            "legacy_rows_excluded": True, "available": False,
        })
        self.assertEqual(result["keywords"]["items"], keyword_rows[:20])
        self.assertEqual(result["keywords"]["limit"], 20)
        self.assertEqual(result["keywords"]["next_offset"], 20)
        self.assertEqual(result["algorithm_results"]["limit"], 100)
        read_algorithms.assert_called_once_with(service, limit=100)
        read_research.assert_called_once_with(service, keyword_page=keyword_page)
        read_keywords.assert_called_once_with(
            service, limit=100, offset=0, include_algorithm_results=False,
        )
        self.assertEqual(
            read_collections.call_args.kwargs["keyword_page"]["items"], keyword_rows[:25],
        )
        self.assertEqual(read_collections.call_args.kwargs["keyword_page"]["limit"], 25)
        read_runs.assert_called_once_with(service, limit=20)

    def test_default_dashboard_projection_skips_all_sqlite_handlers(self):
        projection = {
            "item": {"dataset_id": "dataset-1"},
            "analytics": {"keyword_totals": {"unique": 12}},
            "keywords": {"items": [{"id": "keyword-1"}], "total": 12},
        }
        request = SimpleNamespace(state=SimpleNamespace(
            dashboard_bootstrap_available=True,
            dashboard_bootstrap=projection,
        ), app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(environment_profile="test"),
        )))
        with (
            patch.object(dashboard, "latest_dataset", side_effect=AssertionError),
            patch.object(dashboard, "analytics_overview", side_effect=AssertionError),
            patch.object(dashboard, "latest_dashboard_keywords", side_effect=AssertionError),
            patch.object(dashboard, "validate_public_request_origin"),
        ):
            result = asyncio.run(dashboard.dashboard_bootstrap(
                request,
                q="",
                state="all",
                classification="all",
                evidence="all",
                topic_category_id="",
                collection_ids=[],
                source="",
                sort="recent",
                date_from=None,
                date_to=None,
                limit=20,
                offset=0,
                include_algorithm_results=False,
            ))
        self.assertEqual(result, {
            **projection,
            "analytics": analytics.dashboard_analytics_projection(projection["analytics"]),
            "item": {**projection["item"], "age_seconds": None},
            "keywords": dashboard.dashboard_keyword_projection(projection["keywords"]),
            "new_keywords": {
                "items": [], "total": None, "window_days": 7,
                "legacy_rows_excluded": True, "available": False,
            },
        })

    def test_new_keyword_projection_drops_internal_fields_and_keeps_bounded_evidence(self):
        payload = {
            "items": [{
                "id": "a" * 64, "keyword": "winter coats", "source": "google_web_serp",
                "first_saved_at": "2026-11-30T00:00:00+00:00", "data_mode": "LIVE",
            }],
            "total": 1, "window_days": 7, "legacy_rows_excluded": False,
        }
        assert dashboard.dashboard_new_keyword_projection(payload) == {
            "items": [{
                "id": "a" * 64, "keyword": "winter coats", "source": "google_web_serp",
                "first_saved_at": "2026-11-30T00:00:00+00:00",
            }],
            "total": 1, "window_days": 7, "legacy_rows_excluded": True, "available": True,
        }

    def test_dashboard_keyword_projection_keeps_rendered_metrics_and_drops_detail_metadata(self):
        source_evidence = {
            "source_id": "google_trends",
            "data_source": "GOOGLE_TRENDS",
            "active": True,
            "increase_percentage": 600,
            "search_volume": 75,
            "search_volume_semantics": "PROVIDER_REPORTED_APPROXIMATE_BUCKET",
            "private_query": "discarded from dashboard list",
        }
        payload = {
            "items": [{
                "id": "a" * 64,
                "keyword": "winter coats",
                "source": "google_trends",
                "project": "US / English",
                "observed_at": "2026-11-29T00:00:00Z",
                "data_mode": "LIVE",
                "eligible": 1,
                "evidence": {
                    "data_source": "GOOGLE_TRENDS",
                    "search_volume": 75,
                    "search_volume_semantics": "PROVIDER_REPORTED_APPROXIMATE_BUCKET",
                    "trend_clusters": [source_evidence],
                    "evidence": [source_evidence],
                    "verbose_provider_payload": "discarded from dashboard list",
                },
                "classification_source_evidence": {"verbose": True},
                "entity_description": "discarded from dashboard list",
            }],
            "total": 1,
            "limit": 20,
            "offset": 0,
            "next_offset": None,
        }

        projected = dashboard.dashboard_keyword_projection(payload)

        self.assertEqual(projected["items"][0]["id"], "a" * 64)
        self.assertEqual(projected["items"][0]["evidence"]["search_volume"], 75)
        self.assertEqual(projected["items"][0]["evidence"]["trend_clusters"][0], {
            "active": True,
            "increase_percentage": 600,
            "data_source": "GOOGLE_TRENDS",
            "search_volume": 75,
            "search_volume_semantics": "PROVIDER_REPORTED_APPROXIMATE_BUCKET",
        })
        self.assertEqual(projected["items"][0]["evidence"]["evidence"][0], {
            "source_id": "google_trends",
            "data_source": "GOOGLE_TRENDS",
            "search_volume": 75,
            "search_volume_semantics": "PROVIDER_REPORTED_APPROXIMATE_BUCKET",
        })
        encoded = json.dumps(projected, ensure_ascii=False)
        self.assertNotIn("verbose_provider_payload", encoded)
        self.assertNotIn("classification_source_evidence", encoded)
        self.assertNotIn("private_query", encoded)

    def test_analytics_projection_skips_sqlite_and_refreshes_display_age(self):
        observed = datetime.now(timezone.utc) - timedelta(minutes=2)
        timestamp = observed.isoformat()
        projection = {"last_successful_fetch": {
            "created_at": timestamp, "age_seconds": 0,
        }}
        request = SimpleNamespace(state=SimpleNamespace(
            analytics_overview_available=True,
            analytics_overview=projection,
        ))

        result = analytics.overview(request)

        self.assertGreaterEqual(result["last_successful_fetch"]["age_seconds"], 120)
        self.assertEqual(projection["last_successful_fetch"]["age_seconds"], 0)

    def test_research_bootstrap_preserves_list_filters_in_one_read(self):
        service = object()
        request = SimpleNamespace(state=SimpleNamespace())
        keywords = {"items": [{"id": "keyword-1"}], "total": 1}
        records = {"items": [{"id": "research-1"}], "total": 1}
        with (
            patch.object(research, "_service", return_value=service),
            patch("app.api.datasets.latest_keywords_for_service", return_value=keywords) as read_keywords,
            patch.object(research, "list_research_for_service", return_value=records) as read_records,
        ):
            result = research.research_bootstrap(request, q="solar", status="DRAFT")

        self.assertEqual(result, {"keywords": keywords, "research": records})
        read_keywords.assert_called_once_with(
            service, limit=100, offset=0, include_algorithm_results=False,
        )
        read_records.assert_called_once_with(
            service, q="solar", status="DRAFT", limit=50, offset=0,
        )

    def test_research_bootstrap_uses_saved_default_projection_without_sqlite(self):
        projection = {
            "keywords": {"items": [{"id": "keyword-1", "keyword": "Solar"}]},
            "research": {"items": [{"id": "research-1"}], "total": 1},
        }
        request = SimpleNamespace(state=SimpleNamespace(
            research_bootstrap_available=True,
            research_bootstrap=projection,
        ), app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(environment_profile="test"),
        )))
        with patch.object(research, "_service", side_effect=AssertionError), patch.object(
            research, "validate_public_request_origin",
        ) as validate:
            self.assertEqual(research.research_bootstrap(request, q="", status=None), projection)
        validate.assert_called_once_with(request, "test")

    def test_fast_dashboard_composition_only_accepts_the_unfiltered_default_page(self):
        base = {
            "q": "", "state": "all", "sort": "recent", "limit": "20",
            "offset": "0", "include_algorithm_results": "false",
        }
        encoded = "&".join(f"{key}={value}" for key, value in base.items()).encode()
        self.assertTrue(_default_dashboard_bootstrap_request({
            "path": "/api/v1/dashboard/bootstrap", "query_string": encoded,
        }))
        filtered = encoded + b"&q=solar"
        self.assertFalse(_default_dashboard_bootstrap_request({
            "path": "/api/v1/dashboard/bootstrap", "query_string": filtered,
        }))
        duplicate = encoded + b"&state=all"
        self.assertFalse(_default_dashboard_bootstrap_request({
            "path": "/api/v1/dashboard/bootstrap", "query_string": duplicate,
        }))

    def test_algorithm_projection_only_serves_its_bounded_unfiltered_page(self):
        self.assertTrue(_algorithm_results_projection_request({
            "path": "/api/v1/algorithms/results", "query_string": b"",
        }))
        self.assertTrue(_algorithm_results_projection_request({
            "path": "/api/v1/algorithms/results", "query_string": b"limit=50",
        }))
        self.assertFalse(_algorithm_results_projection_request({
            "path": "/api/v1/algorithms/results", "query_string": b"limit=500",
        }))
        self.assertFalse(_algorithm_results_projection_request({
            "path": "/api/v1/algorithms/results", "query_string": b"limit=50&limit=50",
        }))

    def test_run_history_projection_only_serves_the_initial_unfiltered_cursor_page(self):
        self.assertTrue(_default_run_history_projection_request({
            "path": "/api/v1/runs/history", "query_string": b"",
        }))
        self.assertTrue(_default_run_history_projection_request({
            "path": "/api/v1/runs/history", "query_string": b"limit=20",
        }))
        self.assertTrue(_default_run_history_projection_request({
            "path": "/api/v1/runs/history",
            "query_string": b"limit=20&offset=0&q=&status=&mode=&cursor=",
        }))
        self.assertFalse(_default_run_history_projection_request({
            "path": "/api/v1/runs/history",
            "query_string": b"limit=20&offset=0&q=fetch&status=&mode=&cursor=",
        }))
        self.assertFalse(_default_run_history_projection_request({
            "path": "/api/v1/runs/history",
            "query_string": b"limit=20&offset=0&q=&status=&mode=&cursor=token",
        }))
        self.assertFalse(_default_run_history_projection_request({
            "path": "/api/v1/runs/history",
            "query_string": b"limit=20&offset=20",
        }))

    def test_research_projection_only_serves_the_unfiltered_initial_page(self):
        self.assertTrue(_default_research_bootstrap_request({
            "path": "/api/v1/research/bootstrap", "query_string": b"",
        }))
        self.assertTrue(_default_research_bootstrap_request({
            "path": "/api/v1/research/bootstrap", "query_string": b"q=&status=",
        }))
        self.assertFalse(_default_research_bootstrap_request({
            "path": "/api/v1/research/bootstrap", "query_string": b"q=solar",
        }))
        self.assertFalse(_default_research_bootstrap_request({
            "path": "/api/v1/research/bootstrap", "query_string": b"status=DRAFT",
        }))

    def test_collections_landing_page_uses_versioned_workbench_projection(self):
        projection = {
            "items": [{"collection_id": "c1", "name": "Home"}],
            "suggestions": [],
            "mode": "AUTO_CREATE",
            "summary": {"collections": 1},
            "keyword_page": {"items": [], "total": 0, "limit": 25, "offset": 0},
        }
        request = SimpleNamespace(state=SimpleNamespace(
            collection_workbench_available=True,
            collection_workbench=projection,
        ), app=SimpleNamespace(state=SimpleNamespace(
            settings=SimpleNamespace(environment_profile="test"),
        )))
        with patch.object(collections, "_service", side_effect=AssertionError), patch.object(
            collections, "validate_public_request_origin",
        ) as validate:
            self.assertEqual(collections.list_collections(request), projection)
        validate.assert_called_once_with(request, "test")

    def test_collections_workbench_includes_its_default_keyword_page(self):
        service = SimpleNamespace(store=SimpleNamespace(
            list_collections=lambda: [{"id": "c1"}],
            suggestions=lambda: [],
            workbench_summary=lambda: {"eligible_keywords": 2},
            connect=lambda: None,
        ))
        with (
            patch.object(collections, "_mode", return_value="AUTO_CREATE"),
            patch("app.api.datasets.latest_keywords_for_service", return_value={
                "items": [{"id": "kw1"}], "total": 1, "limit": 25, "offset": 0,
            }) as read_keywords,
        ):
            result = collections.collection_workbench_for_service(service)

        self.assertEqual(result["keyword_page"]["items"][0]["id"], "kw1")
        read_keywords.assert_called_once_with(
            service, limit=25, offset=0, include_algorithm_results=False,
        )


class RunHistoryProjectionTests(unittest.IsolatedAsyncioTestCase):
    def test_local_projection_is_bounded_and_marks_continuation(self):
        rows = [{"fetch_id": f"{index:032x}"} for index in range(21)]
        limits = []
        service = SimpleNamespace(store=SimpleNamespace(
            local_run_history_rows=lambda *, limit: limits.append(limit) or rows,
        ))
        with patch.object(
            analytics, "_history_item_from_job",
            side_effect=lambda row: {"fetch_id": row["fetch_id"]},
        ) as map_item:
            result = analytics.build_local_run_history_projection(service)

        self.assertEqual(len(result["items"]), 20)
        self.assertTrue(result["has_more"])
        self.assertEqual(result["limit"], 20)
        self.assertEqual(map_item.call_count, 20)
        self.assertEqual(limits, [21])

    async def test_initial_history_page_uses_bounded_projection_and_keeps_cursor(self):
        run_id = "a" * 32
        timestamp = "2026-11-25T12:00:00+00:00"
        projection = {
            "items": [{
                "fetch_id": run_id,
                "run_type": "FETCH",
                "status": "PARTIAL",
                "outcome_status": "PARTIAL",
                "mode": "LIVE",
                "source_manifest": "[]",
                "sources": [],
                "run_at": timestamp,
                "created_at": timestamp,
                "updated_at": timestamp,
                "duration_seconds": None,
                "_cursor_local": [timestamp, run_id],
            }],
            "has_more": True,
            "limit": 20,
        }
        request = SimpleNamespace(
            state=SimpleNamespace(
                run_history_projection_available=True,
                run_history_projection=projection,
                distributed_public_fetch=None,
                collection_service=None,
            ),
            app=SimpleNamespace(state=SimpleNamespace(
                read_only=True,
                settings=SimpleNamespace(environment_profile="vercel"),
                read_storage_factory=None,
                distributed_public_fetch=None,
            )),
            headers=SimpleNamespace(get=lambda _name: None),
        )

        result = await analytics._run_history_cursor_page(
            request, "", "", "", 20, "",
        )

        self.assertEqual([item["fetch_id"] for item in result["items"]], [run_id])
        self.assertTrue(result["next_cursor"])
        self.assertNotIn("_cursor_local", result["items"][0])
        self.assertEqual(
            analytics._history_cursor_decode(result["next_cursor"], {
                "q": "", "status": "", "mode": "",
            })["local"],
            [timestamp, run_id],
        )


if __name__ == "__main__":
    unittest.main()
