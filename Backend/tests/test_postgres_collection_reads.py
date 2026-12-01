"""Compare PostgreSQL summaries with the existing SQLite behavior on fixtures."""

import json
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

import pytest
from psycopg import sql

from app.collections.postgres_reads import PostgresCollectionReader
from app.collections.store import CollectionStore
from app.storage.postgres_connection import postgres_connection
from app.storage.postgres_migrations import apply_migrations
from app.storage.sqlite_to_postgres import import_backup


def test_analytics_overview_batches_independent_reads_in_one_pipeline(monkeypatch):
    class Cursor:
        def __init__(self, connection, row=None, rows=()):
            self.connection = connection
            self.row = row
            self.rows = rows

        def _assert_synced(self):
            assert self.connection.pipeline_syncs == 1

        def fetchone(self):
            self._assert_synced()
            return self.row

        def fetchall(self):
            self._assert_synced()
            return list(self.rows)

    class Pipeline:
        def __init__(self, connection):
            self.connection = connection

        def __enter__(self):
            self.connection.in_pipeline = True
            return self

        def __exit__(self, *_):
            self.connection.in_pipeline = False
            return False

        def sync(self):
            self.connection.pipeline_syncs += 1

    class Connection:
        def __init__(self):
            self.pipeline_syncs = 0
            self.analytics_statements = 0
            self.in_pipeline = False
            self.summary_only = False

        def transaction(self):
            return nullcontext()

        def pipeline(self):
            return Pipeline(self)

        def execute(self, query, params=(), **kwargs):
            if str(query).startswith("SET TRANSACTION") or "set_config" in str(query):
                assert self.in_pipeline
                return Cursor(self)
            if not self.in_pipeline:
                return Cursor(self)
            self.analytics_statements += 1
            rows = [
                {"keywords": 0, "eligible": 0, "excluded": 0},
                [], [], [],
                {"google_trends_candidates": 0, "google_search_candidates": 0,
                 "bing_search_candidates": 0},
                [], [], [], None, [], None,
                {"count": 0}, {"count": 0},
            ]
            if self.summary_only:
                rows = [
                    {"keywords": 0, "eligible": 0, "excluded": 0},
                    [], [], [],
                    {"google_trends_candidates": 0, "google_search_candidates": 0,
                     "bing_search_candidates": 0},
                    None, None,
                ]
            result = rows[self.analytics_statements - 1]
            return Cursor(self, row=result if isinstance(result, dict) or result is None else None,
                          rows=result if isinstance(result, list) else ())

    connection = Connection()

    @contextmanager
    def fake_postgres_connection(_environment):
        yield connection

    monkeypatch.setattr("app.collections.postgres_reads.postgres_connection", fake_postgres_connection)
    reader = PostgresCollectionReader({"DATABASE_URL": "postgresql://test"})

    result = reader.analytics_overview_inputs()

    assert result["totals"] == {"keywords": 0, "eligible": 0, "excluded": 0}
    assert result["latest"] is None
    assert result["membership_count"] == result["unassigned_topic_count"] == 0
    assert connection.pipeline_syncs == 1
    assert connection.analytics_statements == 13

    connection.pipeline_syncs = 0
    connection.analytics_statements = 0
    connection.summary_only = True
    summary = reader.analytics_overview_inputs(include_analysis_details=False)
    assert summary["algorithm_rows"] == summary["observations"] == summary["top"] == []
    assert summary["history"] == []
    assert summary["membership_count"] is summary["unassigned_topic_count"] is None
    assert connection.pipeline_syncs == 1
    assert connection.analytics_statements == 7


def test_persisted_read_batches_transaction_setup_in_pipeline(monkeypatch):
    class Cursor:
        def fetchone(self):
            return {"value": 1}

    class Pipeline:
        def __init__(self, connection):
            self.connection = connection

        def __enter__(self):
            self.connection.in_pipeline = True
            self.connection.pipeline_count += 1
            return self

        def __exit__(self, *_):
            self.connection.in_pipeline = False
            return False

    class Connection:
        row_factory = None

        def __init__(self):
            self.in_pipeline = False
            self.pipeline_count = 0
            self.setup_statements = []
            self.operation_after_setup = False

        def transaction(self):
            return nullcontext()

        def pipeline(self):
            return Pipeline(self)

        def execute(self, query, params=(), **kwargs):
            if query.startswith("SET TRANSACTION") or "set_config" in query:
                assert self.in_pipeline
                self.setup_statements.append(query)
            else:
                assert not self.in_pipeline
                assert len(self.setup_statements) == 2
                self.operation_after_setup = True
            return Cursor()

    connection = Connection()

    @contextmanager
    def fake_postgres_connection(_environment):
        yield connection

    monkeypatch.setattr("app.collections.postgres_reads.postgres_connection", fake_postgres_connection)
    reader = PostgresCollectionReader({"DATABASE_URL": "postgresql://test"})

    result = reader._read(lambda db: db.execute("SELECT 1").fetchone()["value"],
                          operation_name="test_read")

    assert result == 1
    assert connection.pipeline_count == 1
    assert connection.setup_statements == [
        "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",
        "SELECT set_config('statement_timeout', '30s', true)",
    ]
    assert connection.operation_after_setup


def test_narrow_dashboard_read_omits_classification_join_only_when_unfiltered():
    reader = PostgresCollectionReader({"DATABASE_URL": "postgresql://test"})

    default_base, *_ = reader._keyword_search_plan(include_classification_join=False)
    unassigned_base, *_ = reader._keyword_search_plan(
        state="unassigned", include_classification_join=False,
    )

    assert "classification_results" not in default_base
    assert "classification_results" in unassigned_base


def test_narrow_dashboard_read_can_reuse_analytics_total_without_count_query():
    class Cursor:
        def fetchall(self):
            return [{"id": "a", "keyword": "alpha", "evidence": {}}]

    class Connection:
        def __init__(self):
            self.queries = []

        def execute(self, query, params=()):
            self.queries.append((query, params))
            return Cursor()

    reader = PostgresCollectionReader({"DATABASE_URL": "postgresql://test"})
    connection = Connection()
    reader._read = lambda operation: operation(connection)

    result = reader.search_dashboard_keywords(limit=20, include_total=False)

    assert len(connection.queries) == 1
    assert "SELECT k.id,k.keyword" in connection.queries[0][0]
    assert "count(*)" not in connection.queries[0][0]
    assert result["items"][0]["keyword"] == "alpha"
    assert result["total"] is None


def test_narrow_dashboard_read_uses_window_total_without_extra_count_query():
    class Cursor:
        def fetchall(self):
            return [{"id": "a", "keyword": "alpha", "evidence": {}, "_match_count": 23}]

    class Connection:
        def __init__(self):
            self.queries = []

        def execute(self, query, params=()):
            self.queries.append((query, params))
            return Cursor()

    reader = PostgresCollectionReader({"DATABASE_URL": "postgresql://test"})
    connection = Connection()
    reader._read = lambda operation: operation(connection)

    result = reader.search_dashboard_keywords(limit=20, offset=0)

    assert len(connection.queries) == 1
    assert "count(*) OVER() AS _match_count" in connection.queries[0][0]
    assert result["total"] == 23
    assert result["items"] == [{"id": "a", "keyword": "alpha", "evidence": {}}]


def test_narrow_dashboard_read_falls_back_to_count_for_empty_page():
    class Cursor:
        def __init__(self, row=None, rows=()):
            self.row = row
            self.rows = rows

        def fetchone(self):
            return self.row

        def fetchall(self):
            return list(self.rows)

    class Connection:
        def __init__(self):
            self.queries = []

        def execute(self, query, params=()):
            self.queries.append((query, params))
            if query.startswith("SELECT count(*) AS total"):
                return Cursor(row={"total": 23})
            return Cursor(rows=[])

    reader = PostgresCollectionReader({"DATABASE_URL": "postgresql://test"})
    connection = Connection()
    reader._read = lambda operation: operation(connection)

    result = reader.search_dashboard_keywords(limit=20, offset=40)

    assert len(connection.queries) == 2
    assert "count(*) OVER() AS _match_count" in connection.queries[0][0]
    assert connection.queries[1][0].startswith("SELECT count(*) AS total")
    assert result["total"] == 23
    assert result["items"] == []
    assert result["next_offset"] is None


def test_summary_and_tree_match_legacy_on_isolated_postgres(tmp_path):
    url = os.environ.get("TRENDSCOUT_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("TRENDSCOUT_TEST_POSTGRES_URL is not configured")
    environment = {"DATABASE_URL": url, "DATABASE_URL_UNPOOLED": url}
    path = Path(tmp_path) / "source.sqlite"
    legacy = CollectionStore(path, data_mode_scope="LIVE")
    root = legacy.create({"name": "Root", "auto_match": False})
    child = legacy.create({"name": "Child", "parent_id": root, "auto_match": False})
    timestamp = "2026-11-25T10:00:00+00:00"
    with legacy.connect() as db:
        for key, eligible, evidence in (("k1", 1, {"views_ceil": 0, "provider_rank": 4}),
                                        ("k2", 1, {"views_ceil": 25, "provider_rank": 2}),
                                        ("k3", 0, {}),
                                        ("k4", 1, {"views_ceil": " +3 items", "provider_rank": "-1x"}),
                                        ("k5", 1, {"views_ceil": False, "provider_rank": True})):
            db.execute("""INSERT INTO keywords(id,keyword,normalized,source,observed_at,data_mode,evidence,eligible)
                VALUES(?,?,?,?,?,?,?,?)""", (key, key, key, "synthetic", "2026-11-25", "LIVE",
                                              json.dumps(evidence), eligible))
        for key, project, mode, eligible in (
            ("candidate-live", "google_trends:daily", "LIVE", 1),
            ("candidate-ineligible", "google_trends:daily", "LIVE", 0),
            ("candidate-prefix-miss", "googleXtrends:daily", "LIVE", 1),
            ("candidate-demo", "google_trends:daily", "DEMO", 1),
        ):
            db.execute("""INSERT INTO keywords(id,keyword,normalized,source,project,observed_at,
                data_mode,evidence,eligible) VALUES(?,?,?,?,?,?,?,?,?)""",
                (key, key, key, "synthetic", project, "2026-11-26T10:00:00+00:00", mode,
                 json.dumps({"candidate": key}), eligible))
        db.execute("""INSERT INTO keywords(id,keyword,normalized,source,project,observed_at,
            data_mode,evidence,eligible) VALUES(?,?,?,?,?,?,?,?,1)""",
            ("candidate-with-verification", "Candidate with verification", "candidate with verification",
             "google_web_serp", "google_trends:US:en", timestamp, "LIVE",
             json.dumps({"data_source": "GOOGLE_TRENDS", "serp_verification": {"source_id": "google_web_serp"},
                         "bing_verification": {"source_id": "bing_web_serp"}})))
        for collection, key in [(item, "k1") for item in sorted((root, child), reverse=True)] + [(child, "k2")]:
            db.execute("""INSERT INTO memberships(collection_id,keyword_id,origin,pinned,created_at)
                VALUES(?,?,'USER',1,?)""", (collection, key, timestamp))
        db.execute("""INSERT INTO dataset_snapshots(dataset_id,status,data_mode,source_manifest,
            provider_record_count,received_record_count,retained_keyword_count,rejected_record_count,
            observation_start,observation_end,fetched_at,quality_flags,processing_status,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", ("dataset", "PARTIAL", "LIVE",
            json.dumps([{"source_id": "synthetic"}]), 3, 3, 2, 0, "2026-11-25", "2026-11-25",
            timestamp, "[]", "COMPLETED", timestamp))
        db.execute("INSERT INTO fetch_jobs(fetch_id,status,updated_at) VALUES(?,?,?)",
                   ("dataset", "COMPLETED", timestamp))
        db.execute("INSERT INTO fetch_jobs(fetch_id,status,updated_at) VALUES(?,?,?)",
                   ("fetch-only", "COMPLETED", "2026-11-25T11:00:00+00:00"))
        db.execute("""INSERT INTO algorithm_results(keyword_id,algorithm_id,version,status,value,metric,unit,
            result_json,input_digest,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)""", ("k1", "score", "1", "COMPLETED",
            0, "metric", "unit", '{"b": 2, "a": 1}', "digest", timestamp))
    backup = Path(tmp_path) / "backup.sqlite"
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as source:
        with closing(sqlite3.connect(backup)) as target:
            source.backup(target)
            target.execute("PRAGMA journal_mode=DELETE")
    schema = "ts_test_" + uuid.uuid4().hex
    created = False
    with postgres_connection(environment, direct=True) as connection:
        connection.autocommit = True
        assert not connection.execute(
            "SELECT EXISTS (SELECT FROM pg_namespace WHERE nspname=%s)", (schema,)
        ).fetchone()[0]
        try:
            apply_migrations(connection, schema=schema)
            created = True
            reader = PostgresCollectionReader(environment, schema=schema, data_mode_scope="LIVE")
            assert reader.latest_dataset() is None
            assert reader.latest_dataset_reuse_summary() is None
            assert reader.list_collections() == []
            import_backup(connection, backup, schema=schema)
            postgres_dataset = reader.latest_dataset()
            status_fields = (
                "source_ingestion_status", "materialization_status",
                "algorithm_processing_status", "ai_classification_status",
            )
            assert {field: postgres_dataset.pop(field) for field in status_fields} == {
                field: "UNKNOWN" for field in status_fields
            }
            legacy_dataset = legacy.latest_dataset()
            assert {field: legacy_dataset.pop(field) for field in status_fields} == {
                field: "UNKNOWN" for field in status_fields
            }
            assert postgres_dataset == legacy_dataset
            assert reader.latest_dataset_reuse_summary() == {
                "dataset_id": "dataset",
                "processing_status": "COMPLETED",
                "source_ingestion_status": "UNKNOWN",
                "materialization_status": "UNKNOWN",
                "algorithm_processing_status": "UNKNOWN",
                "ai_classification_status": "UNKNOWN",
                "source_manifest": [{"source_id": "synthetic"}],
                "policy_restricted_keyword_count": 0,
            }
            query = {"source_id": "synthetic", "project_prefix": "google_trends:",
                     "data_mode": "LIVE", "eligible_only": True, "limit": 10}
            assert reader.keyword_evidence_rows(**query) == legacy.keyword_evidence_rows(**query)
            assert [item["id"] for item in reader.keyword_evidence_rows(**query)] == ["candidate-live"]
            assert reader.fetch_collection_processing_result("dataset") == (
                legacy.fetch_collection_processing_result("dataset")
            ) == {"status": "COMPLETED", "error_code": None}
            assert reader.fetch_collection_processing_result("fetch-only") is None
            assert reader.algorithm_results_overview() == legacy.algorithm_results_overview()
            for options in ({"limit": 1, "offset": 0, "source": "synthetic"},
                            {"source": "synthetic", "algorithm_id": "score", "status": "COMPLETED"}):
                assert reader.algorithm_results_overview(**options) == legacy.algorithm_results_overview(**options)
            assert reader.analytics_overview_inputs() == legacy.analytics_overview_inputs()
            assert reader.analytics_overview_inputs(include_analysis_details=False) == (
                legacy.analytics_overview_inputs(include_analysis_details=False)
            )
            pg_metrics = reader.runtime_storage_metrics("unused-model")
            assert pg_metrics["engine"] == "POSTGRESQL"
            assert pg_metrics["integrity"] is None
            assert pg_metrics["keyword_records"] == 9
            assert pg_metrics["cache_vectors"] == 0 and pg_metrics["database_size_bytes"] > 0
            def canonical_snapshots(rows):
                for row in rows:
                    if isinstance(row.get("source_manifest"), str):
                        row["source_manifest"] = json.loads(row["source_manifest"])
                return rows

            assert canonical_snapshots(reader.recent_dataset_snapshots()) == canonical_snapshots(
                legacy.recent_dataset_snapshots())
            def canonical_run_rows(rows):
                for row in rows:
                    for field in ("source_manifest", "quality_flags", "ai_jobs"):
                        if isinstance(row.get(field), str):
                            row[field] = json.loads(row[field])
                return rows

            pg_run_rows = canonical_run_rows(reader.local_run_history_rows())
            sqlite_run_rows = canonical_run_rows(legacy.local_run_history_rows())
            assert pg_run_rows == sqlite_run_rows, [
                {key: (actual.get(key), expected.get(key))
                 for key in set(actual) | set(expected)
                 if actual.get(key) != expected.get(key)}
                for actual, expected in zip(pg_run_rows, sqlite_run_rows)
            ]
            first_run = legacy.local_run_history_rows(limit=1)[0]
            cursor = (first_run["history_sort_at"], first_run["fetch_id"])
            assert canonical_run_rows(reader.local_run_history_rows(cursor=cursor)) == canonical_run_rows(
                legacy.local_run_history_rows(cursor=cursor))
            assert canonical_run_rows(reader.local_run_history_rows(mode="LIVE")) == canonical_run_rows(
                legacy.local_run_history_rows(mode="LIVE"))
            assert canonical_run_rows(reader.local_run_history_rows(status="PARTIAL", mode="LIVE")) == (
                canonical_run_rows(legacy.local_run_history_rows(status="PARTIAL", mode="LIVE")))
            assert canonical_run_rows(reader.local_run_history_rows(fetch_id="dataset", limit=1)) == (
                canonical_run_rows(legacy.local_run_history_rows(fetch_id="dataset", limit=1)))
            assert sorted(reader.list_collections(), key=lambda item: item["id"]) == sorted(
                legacy.list_collections(), key=lambda item: item["id"])
            assert reader.workbench_summary() == legacy.workbench_summary()
            for options in ({}, {"sort": "views"}, {"sort": "rank"}, {"sort": "keyword", "limit": 2},
                            {"state": "unassigned"}, {"state": "manual"}, {"state": "excluded"},
                            {"evidence": "metric"}, {"evidence": "missing"}, {"evidence": "algorithm"},
                            {"evidence_source": "google_trends"},
                            {"evidence_source": "google_web_serp"},
                            {"evidence_source": "bing_web_serp"},
                            {"evidence_source": "youtube_video_search"},
                            {"topic_category_id": "home_living"},
                            {"collection_ids": [root]}, {"query": "K1"}, {"keyword_id": "k1"},
                            {"ids_only": True, "state": "manual"}, {"include_algorithm_results": False}):
                actual = reader.search_keywords(**options)
                expected = legacy.search_keywords(**options)
                # The legacy membership aggregation has no ORDER BY; compare its
                # members as a set while preserving all other response ordering.
                for result in (actual, expected):
                    for item in result.get("items", []):
                        item["memberships"].sort(key=lambda membership: membership["id"])
                assert actual == expected
            dashboard_page = reader.search_dashboard_keywords(limit=20)
            full_page = reader.search_keywords(limit=20, include_algorithm_results=False)
            projected_fields = {
                "id", "keyword", "source", "project", "observed_at", "data_mode", "eligible", "evidence",
            }
            assert dashboard_page["total"] == full_page["total"]
            assert dashboard_page["items"] == [
                {key: value for key, value in row.items() if key in projected_fields}
                for row in full_page["items"]
            ]
            connection.execute(sql.SQL("DELETE FROM {}.dataset_snapshots").format(sql.Identifier(schema)))
            with legacy.connect() as source:
                source.execute("DELETE FROM dataset_snapshots")
            assert reader.latest_dataset() == legacy.latest_dataset()
        finally:
            if created:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
