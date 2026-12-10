import json

import pytest

from app.algorithms.trend_state import classify_youtube_search_import
from app.api.youtube_trends import _read_import
from app.collections.store import keyword_record
from app.main import _is_vercel_shared_live_request, _vercel_postgres_lightweight_read_request
from app.sources.catalog import YOUTUBE_TRENDS_SOURCE_ID, source_capability
from app.sources.google_trends.youtube_csv import (
    SOURCE_ID,
    YoutubeTrendsCsvError,
    parse_explore_csv,
    persist_explore_csv,
)

CSV = """Danh mục: Tất cả danh mục
TOP
the,100
music,25
zero,0

RISING
music,+1.150%
new query,Breakout
the,+50%
""".encode()


def parse(content=CSV, **overrides):
    scope = {
        "geography": "US",
        "period_start": "2026-12-04",
        "period_end": "2026-12-10",
        "language_scope": "English requested; provider language unfiltered",
    }
    scope.update(overrides)
    return parse_explore_csv(content, **scope)


def test_parses_official_two_section_csv_and_keeps_metrics_separate():
    result = parse()

    assert result["source_id"] == SOURCE_ID
    assert result["provider_id"] == "google_trends_explore_csv"
    assert result["property"] == "YOUTUBE_SEARCH"
    assert result["data_mode"] == "LIVE"
    assert result["delivery_mode"] == "OFFICIAL_CSV_IMPORT"
    assert result["automatic_fetch"] is False
    assert result["top_row_count"] == 3
    assert result["rising_row_count"] == 3
    rows = {item["query"].casefold(): item for item in result["queries"]}
    assert rows["music"]["top"] == {"relative_search_interest": 25, "provider_rank": 2}
    assert rows["music"]["rising"] == {
        "provider_growth_percent": 1150.0,
        "breakout": False,
        "provider_rank": 1,
    }
    assert rows["new query"]["rising"]["provider_growth_percent"] is None
    assert rows["new query"]["rising"]["breakout"] is True
    assert rows["zero"]["top"]["relative_search_interest"] == 0
    assert rows["zero"]["rising"] is None
    assert rows["the"]["top"]["provider_rank"] == 1
    assert rows["the"]["rising"]["provider_rank"] == 3


@pytest.mark.parametrize(
    ("content", "scope"),
    [
        (CSV, {"geography": "CA"}),
        (CSV, {"period_start": "2026-12-11"}),
        (CSV, {"period_start": "2025-01-01", "period_end": "2026-12-10"}),
        (CSV.replace(b"the,100", b"the,101"), {}),
        (CSV.replace(b"music,+1.150%", b"music,-10%"), {}),
        (CSV.replace(b"RISING\n", b"RISING\n", 1).replace(b"TOP\n", b"", 1), {}),
    ],
)
def test_rejects_invalid_scope_or_provider_rows(content, scope):
    with pytest.raises(YoutubeTrendsCsvError):
        parse(content, **scope)


def test_deduplicates_same_query_within_section_and_keeps_cross_section_link():
    content = b"TOP\nSong,20\nsong,20\nRISING\nSONG,+10%\n"
    result = parse(content)

    assert result["query_count"] == 1
    assert result["top_row_count"] == 1
    assert result["rising_row_count"] == 1
    assert result["queries"][0]["top"]["provider_rank"] == 1


def test_rejects_conflicting_duplicates_and_missing_sections():
    conflicting = b"TOP\nsong,20\nSong,21\nRISING\nsong,+10%\n"
    missing = b"TOP\nsong,20\n"

    with pytest.raises(YoutubeTrendsCsvError, match="conflicting duplicate"):
        parse(conflicting)
    with pytest.raises(YoutubeTrendsCsvError, match="non-empty TOP and RISING"):
        parse(missing)


def test_language_declaration_cannot_claim_provider_filtering():
    with pytest.raises(YoutubeTrendsCsvError, match="language scope"):
        parse(language_scope="English")


def test_youtube_search_source_is_partial_and_not_an_automatic_fetch_source():
    source = source_capability(YOUTUBE_TRENDS_SOURCE_ID)
    assert source.readiness == "PARTIAL"
    assert source.default_enabled is False
    assert source.method == "IMPORT"
    assert source.adapter_status == "OFFICIAL_CSV_IMPORT"


def test_keyword_record_keeps_youtube_metrics_separate_and_validates_scope():
    parsed = parse()
    item = parsed["queries"][0]
    record = {
        "canonical_keyword": item["query"],
        "fetched_at": "2026-12-10T12:00:00+00:00",
        "observation_period": parsed["observation_period"],
        "observation_date": "2026-12-10",
        "property": "YOUTUBE_SEARCH",
        "geography": "US",
        "provider_id": "google_trends_explore_csv",
        "language_scope": "unknown",
        "csv_sha256": parsed["csv_sha256"],
        "delivery_mode": "OFFICIAL_CSV_IMPORT",
        "youtube_search_queries": {"top": item["top"], "rising": item["rising"]},
    }
    saved = keyword_record(record, YOUTUBE_TRENDS_SOURCE_ID, "LIVE", snapshot_status="IMPORTED")
    evidence = json.loads(saved["evidence"])
    assert evidence["top"]["relative_search_interest"] == 100
    assert evidence["rising"]["provider_growth_percent"] == 50
    assert evidence["automatic_fetch"] is False
    assert keyword_record(
        {**record, "geography": "CA"}, YOUTUBE_TRENDS_SOURCE_ID, "LIVE",
    ) is None


def test_v5_analysis_uses_top_cohort_but_leaves_rising_without_baseline():
    records = [{
        "source_id": YOUTUBE_TRENDS_SOURCE_ID,
        "canonical_keyword": "top " + str(index),
        "property": "YOUTUBE_SEARCH",
        "geography": "US",
        "observation_date": "2026-12-10",
        "youtube_search_queries": {
            "top": {"relative_search_interest": 100 - index, "provider_rank": index + 1},
            "rising": None,
        },
    } for index in range(5)]
    results = classify_youtube_search_import(records, observation_period_end="2026-12-10")
    assert len(results) == 5
    assert all(result["status"] == "INSUFFICIENT_DATA" for result in results.values())
    assert all(result["current_value"] is not None for result in results.values())
    rising_only = [{
        **records[0],
        "canonical_keyword": "rising only",
        "youtube_search_queries": {
            "top": None,
            "rising": {"provider_growth_percent": 1000, "breakout": False, "provider_rank": 1},
        },
    }]
    assert classify_youtube_search_import(
        rising_only, observation_period_end="2026-12-10",
    ) == {}


def test_vercel_postgres_routes_manual_import_and_latest_readback():
    settings = type("SettingsStub", (), {
        "environment_profile": "vercel",
        "vercel_postgres_runtime_enabled": True,
    })()
    assert _is_vercel_shared_live_request(
        settings, "POST", "/api/v1/youtube-trends/imports", enabled=True,
    )
    assert _is_vercel_shared_live_request(
        settings, "GET", "/api/v1/youtube-trends/imports/latest", enabled=True,
    )
    assert _vercel_postgres_lightweight_read_request(
        "GET", "/api/v1/youtube-trends/imports/latest",
    )


def test_manual_import_receipt_duplicate_guard_and_readback_contract():
    class StoreDouble:
        supports_source_evidence_lineage = True

        def __init__(self):
            self.snapshot = None
            self.keywords = []

        def fetch_processing_snapshot(self, _identifier):
            return self.snapshot

        def persist_cleaned_keywords(self, records, *, source_evidence_rows):
            self.keywords = list(records)
            return {
                "id_remap": {},
                "source_evidence_ids": tuple(row["id"] for row in source_evidence_rows),
                "persistence_stats": {"keyword_rows": len(records)},
            }

        def persist_dataset_snapshot(self, identifier, **values):
            self.snapshot = {
                "dataset_id": identifier,
                "status": values["status"],
                "data_mode": values["data_mode"],
                "source_manifest": values["source_manifest"],
                "fetched_at": values["fetched_at"].isoformat(),
                "quality_flags": values["quality_flags"],
            }

        def fetch_snapshot_keyword_records(self, _identifier, *, source_id):
            assert source_id == YOUTUBE_TRENDS_SOURCE_ID
            return self.keywords

    store = StoreDouble()
    receipt = persist_explore_csv(
        store, CSV, geography="US", period_start="2026-12-04", period_end="2026-12-10",
    )
    assert receipt["status"] == "COMPLETED"
    assert receipt["duplicate_import"] is False
    duplicate = persist_explore_csv(
        store, CSV, geography="US", period_start="2026-12-04", period_end="2026-12-10",
    )
    assert duplicate["import_id"] == receipt["import_id"]
    assert duplicate["duplicate_import"] is True
    assert store.snapshot["source_manifest"][0]["delivery_mode"] == "OFFICIAL_CSV_IMPORT"
    assert store.snapshot["source_manifest"][0]["automatic_fetch"] is False
    assert len(store.keywords) == receipt["query_count"]
    readback = _read_import(type("Service", (), {"store": store})(), receipt["import_id"])
    assert readback["item"]["query_count"] == receipt["query_count"]
    assert readback["item"]["automatic_fetch"] is False
    assert readback["item"]["queries"][0]["geography"] == "US"
