import json
from datetime import datetime, timezone

from app.collections.postgres_reads import PostgresCollectionReader
from app.collections.store import CollectionStore


def _record(identifier, *, observed_at="2026-11-29T00:00:00+00:00", keyword=None):
    value = keyword or f"term-{identifier[0]}"
    return {
        "id": identifier,
        "keyword": value,
        "normalized": value.casefold(),
        "source": "google_web_serp",
        "project": "google_trends:US",
        "observed_at": observed_at,
        "data_mode": "LIVE",
        "evidence": json.dumps({"data_source": "GOOGLE_TRENDS"}),
        "context": "",
    }


def test_new_keyword_summary_counts_first_catalogue_insert_and_ignores_legacy_rows(tmp_path):
    store = CollectionStore(tmp_path / "collections.sqlite3", data_mode_scope="LIVE")
    legacy = _record("b" * 64)
    with store.connect() as db:
        db.execute("""INSERT INTO keywords(id,keyword,normalized,source,project,observed_at,
            data_mode,evidence,context) VALUES(?,?,?,?,?,?,?,?,?)""",
            tuple(legacy[key] for key in ("id", "keyword", "normalized", "source", "project",
                                           "observed_at", "data_mode", "evidence", "context")))

    tracked = _record("a" * 64)
    store.persist_cleaned_keywords([tracked])
    first = store.dashboard_new_keywords(window_days=7, limit=5)
    assert first["total"] == 1
    assert first["legacy_rows_excluded"] is True
    assert [item["id"] for item in first["items"]] == [tracked["id"]]

    changed = _record(tracked["id"], observed_at="2026-11-30T00:00:00+00:00", keyword="term-updated")
    store.persist_cleaned_keywords([changed])
    again = store.dashboard_new_keywords(window_days=7, limit=5)
    assert again["total"] == 1
    assert again["items"][0]["first_saved_at"] == first["items"][0]["first_saved_at"]


def test_new_keyword_summary_validates_bounds(tmp_path):
    store = CollectionStore(tmp_path / "collections.sqlite3")
    for options in ({"window_days": 0}, {"window_days": 31}, {"limit": 0}, {"limit": 21}):
        try:
            store.dashboard_new_keywords(**options)
        except ValueError:
            pass
        else:
            raise AssertionError(f"expected invalid bounds to fail: {options}")


def test_postgres_new_keyword_summary_reads_count_and_rows_in_one_snapshot():
    class Database:
        def __init__(self):
            self.calls = 0
            self.parameters = None

        def execute(self, _query, parameters):
            self.calls += 1
            self.parameters = tuple(parameters)
            return self

        def fetchall(self):
            return [{
                "id": "a" * 64,
                "keyword": "winter coats",
                "source": "google_web_serp",
                "first_saved_at": datetime(2026, 11, 30, tzinfo=timezone.utc),
                "total": 9,
            }]

    reader = PostgresCollectionReader({}, data_mode_scope="LIVE")
    database = Database()
    reader._read = lambda operation, **_kwargs: operation(database)

    result = reader.dashboard_new_keywords(window_days=7, limit=5)

    assert database.calls == 1
    assert database.parameters == (7, "LIVE", 5)
    assert result["total"] == 9
    assert result["items"][0]["first_saved_at"] == "2026-11-30T00:00:00+00:00"
