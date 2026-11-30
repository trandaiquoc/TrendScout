"""Bounded DataForSEO response parsing with explicit query and seed lineage."""

import hashlib
import math
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx

from app.analysis.keyword_identity import normalize_keyword_text
from app.sources.youtube_search_trends.client import (
    DATAFORSEO_PROVIDER_ID,
    US_LOCATION_CODE,
    YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
    YOUTUBE_TRENDS_PARSER_VERSION,
    YouTubeTrendsRequest,
)

_MAX_RESPONSE_BYTES = 2_000_000
_MAX_CANDIDATES = 500


@dataclass(frozen=True)
class YouTubeRelatedQuery:
    keyword: str
    keyword_identity: str
    seed: str
    seed_keyword_id: str | None
    seed_source_id: str | None
    seed_origin: str
    discovery_method: str
    top_relative_value: str | None
    rising_percentage: str | None


@dataclass(frozen=True)
class YouTubeTrendsResult:
    source_id: str
    provider_id: str
    data_mode: str
    market_evidence: str
    property: str
    seed: str
    seed_keyword_id: str | None
    seed_source_id: str | None
    seed_origin: str
    observed_at: datetime
    fetched_at: datetime
    parser_version: str
    queries: tuple[YouTubeRelatedQuery, ...]
    rejected_count: int
    reported_cost_usd: float | None
    request_count: int
    limitations: tuple[str, ...]


def _safe_utc(value: datetime, *, label: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _provider_datetime(value) -> datetime | None:
    if not isinstance(value, str) or len(value) > 64:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _value(value) -> str | None:
    if value is None:
        return None
    if type(value) in {str, int} and len(str(value)) <= 64:
        return str(value)
    if type(value) is float and math.isfinite(value) and len(str(value)) <= 64:
        return str(value)
    return None


def parse_related_query_response(
    response: httpx.Response,
    request: YouTubeTrendsRequest,
    *,
    fetched_at: datetime,
) -> YouTubeTrendsResult:
    """Validate provider scope and keep missing, rejected, and observed values apart."""
    fetched = _safe_utc(fetched_at, label="fetch time")
    if not isinstance(response, httpx.Response):
        raise ValueError("HTTP response is required")
    if response.status_code < 200 or response.status_code >= 300:
        raise ValueError(f"DataForSEO returned HTTP {response.status_code}")
    if len(response.content) > _MAX_RESPONSE_BYTES:
        raise ValueError("DataForSEO response exceeds the bounded payload size")
    try:
        body = response.json()
    except (ValueError, UnicodeError):
        raise ValueError("DataForSEO returned invalid JSON") from None
    if not isinstance(body, dict) or body.get("status_code") != 20000:
        raise ValueError("DataForSEO request did not succeed")
    tasks = body.get("tasks")
    if (not isinstance(tasks, list) or len(tasks) != 1
            or not isinstance(tasks[0], dict) or tasks[0].get("status_code") != 20000):
        raise ValueError("DataForSEO task result is unavailable or failed")
    task = tasks[0]
    result_list = task.get("result")
    if not isinstance(result_list, list) or len(result_list) != 1:
        raise ValueError("DataForSEO returned an unexpected result count")
    result = result_list[0]
    if (not isinstance(result, dict) or result.get("type") != "trends"
            or result.get("location_code") != US_LOCATION_CODE
            or result.get("keywords") != [request.seed]):
        raise ValueError("DataForSEO response scope does not match the request")
    observed = _provider_datetime(result.get("datetime"))
    if observed is None or observed > fetched:
        raise ValueError("DataForSEO result timestamp is missing or invalid")
    items = result.get("items")
    if not isinstance(items, list) or len(items) > 20:
        raise ValueError("DataForSEO returned an invalid item list")
    query_item = next((item for item in items if isinstance(item, dict)
                       and item.get("type") == "google_trends_queries_list"), None)
    if query_item is None:
        raise ValueError("DataForSEO did not return YouTube related-query data")
    query_data = query_item.get("data")
    if not isinstance(query_data, dict):
        raise ValueError("DataForSEO related-query data is malformed")

    query_values: dict[str, dict] = {}
    rejected = 0
    for role in ("top", "rising"):
        rows = query_data.get(role)
        if not isinstance(rows, list):
            rejected += 1
            continue
        if len(rows) > _MAX_CANDIDATES:
            rejected += len(rows) - _MAX_CANDIDATES
            rows = rows[:_MAX_CANDIDATES]
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("query"), str):
                rejected += 1
                continue
            try:
                keyword, identity = normalize_keyword_text(row["query"])
            except (TypeError, ValueError):
                rejected += 1
                continue
            if not keyword or len(keyword) > 256 or "\x00" in keyword:
                rejected += 1
                continue
            digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
            if digest not in query_values and len(query_values) >= _MAX_CANDIDATES:
                rejected += 1
                continue
            value = _value(row.get("value"))
            candidate = query_values.setdefault(digest, {
                "keyword": keyword,
                "keyword_identity": digest,
                "seed": request.seed,
                "seed_keyword_id": request.seed_keyword_id,
                "seed_source_id": request.seed_source_id,
                "seed_origin": request.seed_origin,
                "discovery_method": "YOUTUBE_SEARCH_RELATED_QUERY",
                "top_relative_value": None,
                "rising_percentage": None,
            })
            metric = "top_relative_value" if role == "top" else "rising_percentage"
            candidate[metric] = value

    queries = tuple(YouTubeRelatedQuery(**candidate) for candidate in query_values.values())

    reported_cost = task.get("cost")
    if (type(reported_cost) not in {int, float} or reported_cost < 0
            or isinstance(reported_cost, float) and not math.isfinite(reported_cost)):
        reported_cost = None
    return YouTubeTrendsResult(
        source_id=YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
        provider_id=DATAFORSEO_PROVIDER_ID,
        data_mode="LIVE",
        market_evidence="US_COUNTRY_SCOPED",
        property="youtube",
        seed=request.seed,
        seed_keyword_id=request.seed_keyword_id,
        seed_source_id=request.seed_source_id,
        seed_origin=request.seed_origin,
        observed_at=observed,
        fetched_at=fetched,
        parser_version=YOUTUBE_TRENDS_PARSER_VERSION,
        queries=queries,
        rejected_count=rejected,
        reported_cost_usd=reported_cost,
        request_count=1,
        limitations=(
            "Google Trends reports relative interest, not absolute query volume.",
            "Discovery is seeded; returned query candidates retain their seed lineage.",
            "US country scope is not evidence of searcher residence or purchase intent.",
        ),
    )
