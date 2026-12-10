"""Validate official Google Trends Explore query CSV exports for YouTube Search."""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
from datetime import date, datetime, timezone

SOURCE_ID = "google_trends_youtube_search"
PROPERTY = "YOUTUBE_SEARCH"
PROVIDER_ID = "google_trends_explore_csv"
MAX_CSV_BYTES = 1_000_000
MAX_ROWS = 500
_BREAKOUT = {"breakout", "đột phá"}


class YoutubeTrendsCsvError(ValueError):
    """An official Explore export or its declared scope is invalid."""


def parse_explore_csv(
    content: bytes,
    *,
    geography: str,
    period_start: str,
    period_end: str,
    language_scope: str = "unknown",
) -> dict:
    """Parse the two-section TOP/RISING CSV emitted by Google Trends Explore.

    The export itself does not carry property, geography, or observation-window
    metadata. Those values are therefore required import declarations and stay
    separate from provider-reported row metrics.
    """
    if not isinstance(content, bytes) or not content or len(content) > MAX_CSV_BYTES:
        raise YoutubeTrendsCsvError("CSV must be non-empty and at most 1 MB")
    if geography != "US":
        raise YoutubeTrendsCsvError("only US geography is accepted")
    start = _iso_date(period_start, "period_start")
    end = _iso_date(period_end, "period_end")
    if start > end:
        raise YoutubeTrendsCsvError("period_start must not follow period_end")
    if (end - start).days > 366:
        raise YoutubeTrendsCsvError("observation periods longer than 12 months are unsupported")
    if language_scope not in {"unknown", "English requested; provider language unfiltered"}:
        raise YoutubeTrendsCsvError("language scope must preserve the unfiltered provider limitation")
    try:
        text = content.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise YoutubeTrendsCsvError("CSV must be UTF-8") from exc
    if "\x00" in text:
        raise YoutubeTrendsCsvError("CSV contains NUL characters")

    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    queries: dict[str, dict] = {}
    section = None
    section_rows = {"TOP": 0, "RISING": 0}
    for line_number, row in enumerate(reader, start=1):
        if not row or (len(row) == 1 and not row[0].strip()):
            continue
        marker = row[0].strip().lstrip("\ufeff").upper()
        if len(row) == 1 and marker in {"TOP", "RISING"}:
            if section == marker:
                raise YoutubeTrendsCsvError(f"duplicate {marker} section at line {line_number}")
            section = marker
            continue
        if section not in {"TOP", "RISING"}:
            # The official file includes a localized category heading before
            # the data sections; preserve no assumptions about its translation.
            continue
        if len(row) != 2:
            raise YoutubeTrendsCsvError(f"expected two columns at line {line_number}")
        query = _normalize_query(row[0])
        if not query:
            raise YoutubeTrendsCsvError(f"empty query at line {line_number}")
        value_text = row[1].strip()
        key = query.casefold()
        item = queries.setdefault(key, {"query": query, "top": None, "rising": None})
        existing = item[section.lower()]
        if section == "TOP":
            value = _top_value(value_text, line_number)
            entry = {"relative_search_interest": value, "provider_rank": section_rows[section] + 1}
        else:
            growth = _growth_value(value_text, line_number)
            entry = {
                "provider_growth_percent": growth,
                "breakout": growth is None,
                "provider_rank": section_rows[section] + 1,
            }
        if existing is not None:
            # Repeated identical lines do not change the first provider rank.
            # Compare reported metric values, then keep the first occurrence.
            comparable_existing = {
                field: value for field, value in existing.items()
                if field != "provider_rank"
            }
            comparable_entry = {
                field: value for field, value in entry.items()
                if field != "provider_rank"
            }
            if comparable_existing != comparable_entry:
                raise YoutubeTrendsCsvError(
                    f"conflicting duplicate query in {section} at line {line_number}"
                )
            continue
        item[section.lower()] = entry
        section_rows[section] += 1
        if len(queries) > MAX_ROWS:
            raise YoutubeTrendsCsvError(f"CSV exceeds {MAX_ROWS} unique queries")

    if not section_rows["TOP"] or not section_rows["RISING"]:
        raise YoutubeTrendsCsvError("CSV must contain non-empty TOP and RISING sections")
    digest = hashlib.sha256(content).hexdigest()
    return {
        "source_id": SOURCE_ID,
        "provider_id": PROVIDER_ID,
        "property": PROPERTY,
        "geography": geography,
        "language_scope": language_scope,
        "observation_period": {"start": start.isoformat(), "end": end.isoformat()},
        "metric_definitions": {
            "top": "Google Trends relative search interest, provider scale 0-100 for this request; not search volume",
            "rising": "Google Trends provider-reported percentage growth versus preceding equal-length period; Breakout has no numeric value",
        },
        "data_mode": "LIVE",
        "delivery_mode": "OFFICIAL_CSV_IMPORT",
        "automatic_fetch": False,
        "csv_sha256": digest,
        "query_count": len(queries),
        "top_row_count": section_rows["TOP"],
        "rising_row_count": section_rows["RISING"],
        "queries": tuple(queries.values()),
    }


def persist_explore_csv(
    store,
    content: bytes,
    *,
    geography: str,
    period_start: str,
    period_end: str,
    language_scope: str = "unknown",
    imported_at: datetime | None = None,
) -> dict:
    """Persist a validated Explore export into the existing PostgreSQL evidence ledger."""
    if not getattr(store, "supports_source_evidence_lineage", False):
        raise YoutubeTrendsCsvError("PostgreSQL source-evidence storage is required")
    parsed = parse_explore_csv(
        content, geography=geography, period_start=period_start,
        period_end=period_end, language_scope=language_scope,
    )
    imported_at = imported_at or datetime.now(timezone.utc)
    if (not isinstance(imported_at, datetime) or imported_at.tzinfo is None
            or imported_at.utcoffset() is None):
        raise YoutubeTrendsCsvError("import timestamp must include a timezone")
    imported_at = imported_at.astimezone(timezone.utc)
    identity = "\n".join((
        SOURCE_ID, parsed["csv_sha256"], geography, period_start, period_end,
        language_scope,
    ))
    dataset_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    existing = store.fetch_processing_snapshot(dataset_id)
    if existing is not None:
        return {
            "import_id": dataset_id, "status": "COMPLETED", "duplicate_import": True,
            "delivery_mode": "OFFICIAL_CSV_IMPORT", "automatic_fetch": False,
            "query_count": parsed["query_count"],
            "top_row_count": parsed["top_row_count"],
            "rising_row_count": parsed["rising_row_count"],
            "csv_sha256": parsed["csv_sha256"],
        }

    from app.algorithms.trend_state import classify_youtube_search_import
    from app.collections.source_lineage import (
        build_source_evidence,
        remap_source_evidence_keyword_ids,
    )
    from app.collections.store import keyword_record

    fetched_at = imported_at.isoformat()
    source_records = [{
        "source_id": SOURCE_ID,
        "keyword_extraction_mode": "DIRECT_KEYWORD",
        "canonical_keyword": item["query"],
        "provider_id": PROVIDER_ID,
        "property": PROPERTY,
        "geography": geography,
        "language_scope": language_scope,
        "observation_period": parsed["observation_period"],
        "observation_date": period_end,
        "fetched_at": fetched_at,
        "delivery_mode": "OFFICIAL_CSV_IMPORT",
        "automatic_fetch": False,
        "csv_sha256": parsed["csv_sha256"],
        "youtube_search_queries": {"top": item["top"], "rising": item["rising"]},
        "source_url": "https://trends.google.com/trends/explore",
    } for item in parsed["queries"]]
    analyses = classify_youtube_search_import(
        source_records, observation_period_end=period_end,
    )
    for record in source_records:
        record["trend_analysis"] = analyses.get(record["canonical_keyword"])
    cleaned = [
        keyword_record(record, SOURCE_ID, "LIVE", snapshot_status="IMPORTED")
        for record in source_records
    ]
    if len(cleaned) != len(source_records) or any(item is None for item in cleaned):
        raise YoutubeTrendsCsvError("validated rows failed keyword normalization")
    source_result = {
        "source_id": SOURCE_ID, "status": "SUCCESS", "data_mode": "LIVE",
        "delivery_state": "IMPORTED", "records": source_records,
    }
    lineage = build_source_evidence([source_result])
    if lineage["untracked_record_count"] or len(lineage["rows"]) != len(cleaned):
        raise YoutubeTrendsCsvError("source provenance could not be normalized")
    persisted = store.persist_cleaned_keywords(
        cleaned, source_evidence_rows=lineage["rows"],
    )
    lineage_rows = remap_source_evidence_keyword_ids(
        lineage["rows"], persisted.get("id_remap", {}),
    )
    manifest = [{
        "source_id": SOURCE_ID,
        "display_name": "YouTube Search (Google Trends)",
        "provider_id": PROVIDER_ID,
        "property": PROPERTY,
        "status": "SUCCESS",
        "data_mode": "LIVE",
        "delivery_state": "IMPORTED",
        "delivery_mode": "OFFICIAL_CSV_IMPORT",
        "automatic_fetch": False,
        "geography": geography,
        "language_scope": language_scope,
        "observation_period": parsed["observation_period"],
        "csv_sha256": parsed["csv_sha256"],
        "record_count": len(cleaned),
        "received_record_count": len(cleaned),
        "coverage": {
            "top_rows": parsed["top_row_count"],
            "rising_rows": parsed["rising_row_count"],
            "provider_query_limit": "Google Trends Explore CSV rows only",
        },
    }]
    store.persist_dataset_snapshot(
        dataset_id,
        status="COMPLETED",
        data_mode="LIVE",
        source_manifest=manifest,
        provider_record_count=len(cleaned),
        received_record_count=len(cleaned),
        retained_keyword_count=len(cleaned),
        rejected_record_count=0,
        observation_start=period_start,
        observation_end=period_end,
        fetched_at=imported_at,
        quality_flags=[
            "OFFICIAL_CSV_IMPORT_NOT_AUTOMATIC_FETCH",
            "QUERY_LANGUAGE_UNFILTERED",
            "HISTORICAL_TREND_BASELINE_NOT_ESTABLISHED",
            "TOP_LIST_COHORT_IS_CENSORED",
        ],
        processing_status="COMPLETED",
        source_ingestion_status="IMPORTED",
        materialization_status="COMPLETED",
        algorithm_processing_status="COMPLETED",
        ai_classification_status="NOT_REQUESTED",
        created_at=imported_at,
        source_evidence_rows=lineage_rows,
        source_evidence_ids_already_persisted=persisted.get("source_evidence_ids", ()),
    )
    return {
        "import_id": dataset_id,
        "status": "COMPLETED",
        "duplicate_import": False,
        "delivery_mode": "OFFICIAL_CSV_IMPORT",
        "automatic_fetch": False,
        "query_count": len(cleaned),
        "top_row_count": parsed["top_row_count"],
        "rising_row_count": parsed["rising_row_count"],
        "trend_analysis_count": len(analyses),
        "csv_sha256": parsed["csv_sha256"],
        "persistence_stats": persisted.get("persistence_stats", {}),
    }


def _iso_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise YoutubeTrendsCsvError(f"{field} must be an ISO date")
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise YoutubeTrendsCsvError(f"{field} must be an ISO date") from exc
    if parsed.isoformat() != value:
        raise YoutubeTrendsCsvError(f"{field} must use YYYY-MM-DD")
    return parsed


def _normalize_query(value: str) -> str:
    if not isinstance(value, str):
        return ""
    normalized = " ".join(unicodedata.normalize("NFC", value).split())
    if len(normalized) > 256 or any(ord(char) < 32 for char in normalized):
        raise YoutubeTrendsCsvError("query exceeds the 256-character limit or contains controls")
    return normalized


def _top_value(value: str, line_number: int) -> int:
    if not re.fullmatch(r"(?:0|[1-9]\d?|100)", value):
        raise YoutubeTrendsCsvError(f"invalid TOP interest value at line {line_number}")
    result = int(value)
    if result > 100:
        raise YoutubeTrendsCsvError(f"TOP interest must be between 0 and 100 at line {line_number}")
    return result


def _growth_value(value: str, line_number: int) -> float | None:
    if value.casefold() in _BREAKOUT:
        return None
    if not re.fullmatch(r"\+?[\d.,]+%", value):
        raise YoutubeTrendsCsvError(f"invalid RISING growth value at line {line_number}")
    number = value.removeprefix("+").removesuffix("%")
    if "." in number and "," in number:
        decimal = "." if number.rfind(".") > number.rfind(",") else ","
        thousands = "," if decimal == "." else "."
        number = number.replace(thousands, "").replace(decimal, ".")
    elif "." in number or "," in number:
        separator = "." if "." in number else ","
        whole, *fraction = number.split(separator)
        if len(fraction) > 1:
            number = whole + "".join(fraction)
        elif len(fraction[0]) == 3:
            number = whole + fraction[0]
        else:
            number = whole + "." + fraction[0]
    try:
        growth = float(number)
    except ValueError as exc:
        raise YoutubeTrendsCsvError(f"invalid RISING growth value at line {line_number}") from exc
    if growth < 0 or growth > 1_000_000:
        raise YoutubeTrendsCsvError(f"RISING growth is outside the supported range at line {line_number}")
    return growth
