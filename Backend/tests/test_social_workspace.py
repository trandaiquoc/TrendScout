from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
from psycopg import sql

from app.api.social import router as social_router
from app.collections import postgres_reads
from app.collections.postgres_reads import PostgresCollectionReader
from app.collections.store import CollectionStore
from app.main import (
    _is_vercel_shared_live_request,
    _vercel_collection_snapshot_required,
    _vercel_postgres_lightweight_read_request,
)


def _insert_keyword(store, identifier, *, source, data_mode="LIVE", status="CLASSIFIED"):
    topic_ids = '["health_fitness.fitness"]'
    with store.connect() as db:
        db.execute("""INSERT INTO keywords(
            id,keyword,normalized,source,project,observed_at,data_mode,evidence,context,eligible,rejection_reason
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?)""", (
            identifier, identifier, identifier, source, "", "2026-11-29T00:00:00Z",
            data_mode, "{}", "", 1, None,
        ))
        db.execute("""INSERT INTO classification_results(
            keyword_id,entity_type,entity_id,entity_description,topic_category_ids,subcategory_ids,
            classification_status,confidence_level,commercial_relevance,classification_method,
            classification_version,taxonomy_version,rule_evidence,source_evidence,review_status,
            classified_at,classification_reason
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            identifier, "TOPIC", None, "", topic_ids, "[]", status, "HIGH", "NOT_ASSESSED",
            "RULE", "test", "topics-v1.5", "[]", "{}", "AUTO",
            "2026-11-29T00:00:00Z", "",
        ))


def test_sqlite_social_topics_are_live_classified_and_separated_by_permitted_source(tmp_path):
    store = CollectionStore(tmp_path / "collections.sqlite")
    _insert_keyword(store, "google-live", source="google_web_serp")
    _insert_keyword(store, "wikimedia-live", source="wikimedia_pageviews_top_per_country")
    _insert_keyword(store, "google-synthetic", source="google_web_serp", data_mode="SYNTHETIC")
    _insert_keyword(store, "youtube-live", source="youtube_video_search")
    _insert_keyword(store, "google-unknown", source="google_web_serp", status="UNKNOWN")
    _insert_keyword(store, "google-excluded", source="google_web_serp")
    with store.connect() as db:
        db.execute("""INSERT INTO keyword_decisions(keyword_id,decision,reason,updated_at)
            VALUES(?,?,?,?)""", ("google-excluded", "EXCLUDED", "test", "2026-11-29T00:00:00Z"))

    result = store.social_workspace_bootstrap(limit=30, offset=0)

    assert result["videos"] == []
    assert result["video_total"] == 0
    assert result["video_retention_days"] == 30
    assert len(result["consumer_topics"]) == 1
    topic = result["consumer_topics"][0]
    assert topic["category_id"] == "health_fitness.fitness"
    assert {item["source_id"]: item["keyword_count"] for item in topic["sources"]} == {
        "google_web_serp": 1,
        "wikimedia_pageviews_top_per_country": 1,
    }


def test_social_api_is_read_only_bounded_and_no_store():
    class Store:
        def __init__(self):
            self.calls = []

        def social_workspace_bootstrap(self, *, limit=30, offset=0):
            self.calls.append((limit, offset))
            return {"videos": [], "video_total": 0, "consumer_topics": []}

    store = Store()
    app = FastAPI()
    app.include_router(social_router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    app.state.collection_service = SimpleNamespace(store=store)

    with TestClient(app) as client:
        response = client.get("/api/v1/social/bootstrap?limit=15&offset=30")
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert store.calls == [(15, 30)]
        assert client.get("/api/v1/social/bootstrap?limit=0").status_code == 422
        assert client.post("/api/v1/social/bootstrap").status_code == 405


def test_vercel_social_get_uses_read_context_and_post_is_not_dispatched():
    settings = SimpleNamespace(
        environment_profile="vercel",
        vercel_shared_live_enabled=True,
        vercel_postgres_runtime_enabled=True,
    )
    path = "/api/v1/social/bootstrap"

    assert _is_vercel_shared_live_request(settings, "GET", path, enabled=True)
    assert _vercel_collection_snapshot_required("GET", path)
    assert _vercel_postgres_lightweight_read_request("GET", path)
    assert not _is_vercel_shared_live_request(settings, "POST", path, enabled=True)


def test_postgres_social_read_projects_only_bounded_metadata_and_checks_live_scope(monkeypatch):
    retained_at = datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc)
    expiry_at = datetime(2026, 12, 30, 8, 0, tzinfo=timezone.utc)

    class Cursor:
        def __init__(self, *, one=None, many=()):
            self.one = one
            self.many = list(many)

        def fetchone(self):
            return self.one

        def fetchall(self):
            return self.many

    class Database:
        row_factory = None

        def __init__(self):
            self.calls = []
            self.index = 0

        @contextmanager
        def transaction(self):
            yield self

        @contextmanager
        def pipeline(self):
            yield self

        def execute(self, query, parameters=()):
            self.calls.append((query, parameters))
            index = self.index
            self.index += 1
            if index in {0, 1}:
                return Cursor()
            if index == 2:
                return Cursor(one={"total": 1})
            if index == 3:
                return Cursor(many=[{
                    "evidence_id": "evidence-1",
                    "observation": {
                        "kind": "youtube_search_observation",
                        "video_id": "abcdefghijk",
                        "title": "Saved title",
                        "channel_title": "Saved channel",
                        "published_at": "2026-11-28T12:00:00Z",
                        "result_rank": 4,
                        "query": "winter sports",
                        "market_filter": "US",
                        "language_filter": "en",
                        "watch_url": "https://example.invalid/",
                    },
                    "observed_at": retained_at,
                    "collected_at": retained_at,
                    "expires_at": expiry_at,
                }])
            if index == 4:
                return Cursor(many=[{
                    "category_id": "health_fitness.fitness",
                    "source": "google_web_serp",
                    "keyword_count": 2,
                }])
            raise AssertionError("unexpected PostgreSQL read")

    database = Database()

    class ConnectionContext:
        def __enter__(self):
            return database

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr(postgres_reads, "postgres_connection", lambda _environment: ConnectionContext())
    reader = PostgresCollectionReader({}, data_mode_scope="LIVE")

    result = reader.social_workspace_bootstrap(limit=30, offset=0)

    assert result["video_total"] == 1
    assert result["videos"][0] == {
        "evidence_id": "evidence-1",
        "video_id": "abcdefghijk",
        "title": "Saved title",
        "channel_title": "Saved channel",
        "published_at": "2026-11-28T12:00:00Z",
        "result_rank": 4,
        "query": "winter sports",
        "market_filter": "US",
        "language_filter": "en",
        "source_url": "https://www.youtube.com/watch?v=abcdefghijk",
        "observed_at": retained_at,
        "collected_at": retained_at,
        "expires_at": expiry_at,
    }
    assert result["consumer_topics"][0]["sources"] == [{
        "source_id": "google_web_serp", "keyword_count": 2,
    }]
    assert all(isinstance(query, sql.Composable) for query, _params in database.calls[2:])
    assert database.calls[3][1] == ("LIVE", 30, 0)
    assert database.calls[4][1] == (
        "LIVE",
        ["wikimedia_pageviews_top_per_country", "google_web_serp", "bing_web_serp"],
        "LIVE",
    )
