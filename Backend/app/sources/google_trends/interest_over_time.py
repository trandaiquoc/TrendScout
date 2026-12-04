"""SerpApi Google Trends historical interest adapter.

Interest indices are normalized within the query set and date range returned by
Google Trends. They are not search-volume counts or the Trending Now metric.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone

import httpx
from psycopg.types.json import Jsonb

from app.analysis.keyword_identity import normalize_keyword_text
from app.sources.catalog import source_capability
from app.sources.http_policy import HttpPolicy

SOURCE_ID = "google_web_serp"
ENGINE = "google_trends"
DATA_TYPE = "TIMESERIES"
GEO = "US"
DATE_RANGE = "today 12-m"
METRIC = "google_trends_interest_index"
UNIT = "normalized_index_0_100"
ALGORITHM_ID = "google-trends-interest-baseline"
ALGORITHM_VERSION = "1.0.0"
PARSER_VERSION = "google-trends-timeseries-v1"
MAX_QUERIES = 5
MAX_TIMELINE_ROWS = 1000
_LIVE_CONSTRUCTION = object()
_MAX_RESPONSE_BYTES = 2_000_000


@dataclass(frozen=True)
class InterestObservation:
    query: str
    observed_at: datetime
    index: int


def build_interest_params(queries, *, date_range=DATE_RANGE):
    """Build a bounded US timeline request without credentials."""
    if not isinstance(queries, (list, tuple)) or not 1 <= len(queries) <= MAX_QUERIES:
        raise ValueError("one to five Google Trends queries are required")
    if date_range != DATE_RANGE:
        raise ValueError("only the registered trailing 12-month window is supported")
    normalized = []
    seen = set()
    for query in queries:
        if not isinstance(query, str):
            raise ValueError("invalid query")
        display, identity = normalize_keyword_text(query)
        if identity in seen:
            raise ValueError("duplicate query")
        seen.add(identity)
        normalized.append(display)
    return {"engine": ENGINE, "data_type": DATA_TYPE,
            "q": ",".join(normalized), "geo": GEO, "date": date_range}


def parse_interest_over_time(payload, *, queries, fetched_at):
    """Validate provider rows and return only explicit, query-matched values."""
    params = build_interest_params(queries)
    if (not isinstance(fetched_at, datetime) or fetched_at.tzinfo is None
            or fetched_at.utcoffset() is None):
        raise ValueError("timezone-aware fetch time is required")
    if not isinstance(payload, dict):
        raise ValueError("invalid Google Trends response")
    metadata = payload.get("search_metadata")
    rows = payload.get("interest_over_time")
    status = metadata.get("status") if isinstance(metadata, dict) else None
    if status not in {"Success", "Cached"}:
        safe_status = status if status in {"Success", "Cached", "Error", "Processing"} else "UNKNOWN"
        raise ValueError(f"Google Trends provider response status={safe_status};"
                         f"error_field={payload.get('error') is not None}")
    provider_error_present = payload.get("error") is not None
    timeline = rows.get("timeline_data") if isinstance(rows, dict) else None
    timeline_status = "AVAILABLE"
    if rows is None or isinstance(rows, dict) and timeline is None:
        timeline = []
        timeline_status = "UNAVAILABLE"
    elif (not isinstance(rows, dict) or not isinstance(timeline, list)
          or len(timeline) > MAX_TIMELINE_ROWS):
        raise ValueError("Google Trends timeline structure is invalid")
    elif not timeline:
        timeline_status = "UNAVAILABLE"
    expected = {normalize_keyword_text(q)[1]: normalize_keyword_text(q)[0]
                for q in queries}
    observations = {query: [] for query in expected.values()}
    seen = set()
    for row in timeline:
        if not isinstance(row, dict):
            raise ValueError("invalid timeline row")
        stamp = row.get("timestamp")
        if isinstance(stamp, str) and stamp.isascii() and stamp.isdigit():
            stamp = int(stamp)
        if type(stamp) is not int or not 0 <= stamp <= 4_102_444_800:
            raise ValueError("invalid timeline timestamp")
        observed_at = datetime.fromtimestamp(stamp, tz=timezone.utc)
        values = row.get("values")
        if not isinstance(values, list) or len(values) > MAX_QUERIES:
            raise ValueError("invalid timeline values")
        for item in values:
            if not isinstance(item, dict):
                raise ValueError("invalid timeline value")
            query = item.get("query")
            if not isinstance(query, str):
                raise ValueError("timeline query label is missing")
            identity = normalize_keyword_text(query)[1]
            canonical = expected.get(identity)
            if canonical is None:
                continue
            raw_value = item.get("extracted_value", item.get("value"))
            if isinstance(raw_value, str) and raw_value.strip().isdigit():
                raw_value = int(raw_value.strip())
            if type(raw_value) not in (int, float):
                continue
            if (type(raw_value) is float and not math.isfinite(raw_value)
                    or raw_value < 0 or raw_value > 100):
                raise ValueError("invalid normalized index")
            numeric = int(raw_value)
            if numeric != raw_value:
                raise ValueError("normalized index must be an integer")
            marker = (canonical, stamp)
            if marker in seen:
                raise ValueError("duplicate query timestamp")
            seen.add(marker)
            observations[canonical].append(InterestObservation(canonical, observed_at, numeric))
    return {
        "source_id": SOURCE_ID,
        "provider_id": "serpapi_google_trends_interest_over_time",
        "engine": params["engine"], "data_type": params["data_type"],
        "geo": params["geo"], "date_range": params["date"],
        "fetched_at": fetched_at.astimezone(timezone.utc),
        "cache_state": "CACHED" if metadata.get("status") == "Cached" else "UNKNOWN",
        "timeline_status": timeline_status,
        "provider_error_present": provider_error_present,
        "parser_version": PARSER_VERSION,
        "observations": {key: tuple(sorted(value, key=lambda item: item.observed_at))
                         for key, value in observations.items()},
    }


def build_interest_baseline(keyword_id, observations, *, minimum_points=8, window_points=4):
    """Compare two adjacent windows for one query; never compare across queries."""
    if (not isinstance(keyword_id, str) or not keyword_id.strip()
            or not isinstance(observations, (list, tuple))
            or type(minimum_points) is not int or type(window_points) is not int
            or window_points < 2 or minimum_points < window_points * 2):
        raise ValueError("invalid Google Trends baseline input")
    ordered = sorted(observations, key=lambda item: item.observed_at)
    unique = []
    seen = set()
    for item in ordered:
        if (not isinstance(item, InterestObservation) or type(item.index) is not int
                or not 0 <= item.index <= 100 or item.observed_at.tzinfo is None):
            raise ValueError("invalid Google Trends observation")
        stamp = item.observed_at.astimezone(timezone.utc)
        if stamp in seen:
            raise ValueError("duplicate Google Trends observation")
        seen.add(stamp)
        unique.append((stamp, item.index))
    digest = hashlib.sha256(json.dumps(
        [[stamp.isoformat(), value] for stamp, value in unique],
        separators=(",", ":"),
    ).encode()).hexdigest()
    result = {"algorithm_id": ALGORITHM_ID, "version": ALGORITHM_VERSION,
              "keyword_id": keyword_id, "status": "INSUFFICIENT_BASELINE",
              "reason_code": "MINIMUM_POINTS_NOT_MET", "metric": METRIC,
              "unit": "percent_change_vs_previous_4_points", "value": None,
              "support_count": len(unique), "baseline_points": 0,
              "recent_points": 0, "input_digest": digest,
              "source_scope": {"source_id": SOURCE_ID, "geo": GEO,
                               "date_range": DATE_RANGE, "provider_metric": METRIC,
                               "provider_unit": UNIT, "comparison": "per_query_adjacent_mean"}}
    if len(unique) < minimum_points:
        return result
    baseline = [v for _, v in unique[-window_points * 2:-window_points]]
    recent = [v for _, v in unique[-window_points:]]
    result.update(baseline_points=len(baseline), recent_points=len(recent))
    baseline_mean = sum(baseline) / len(baseline)
    recent_mean = sum(recent) / len(recent)
    if baseline_mean == 0:
        result["reason_code"] = "ZERO_BASELINE"
        return result
    change = round((recent_mean - baseline_mean) / baseline_mean * 100, 2)
    result.update(status="AVAILABLE", reason_code=None, value=change,
                  baseline_mean=round(baseline_mean, 4), recent_mean=round(recent_mean, 4),
                  reason_code_details="Derived from Google normalized indices; not demand or search volume.")
    return result


def persist_interest_batch(session, keyword_ids_by_query, parsed, *, snapshot_status="SUCCESS"):
    """Persist source observations and one explainable baseline result per query."""
    if (not isinstance(keyword_ids_by_query, dict)
            or snapshot_status not in {"SUCCESS", "PARTIAL"}
            or not isinstance(parsed, dict)
            or parsed.get("source_id") != SOURCE_ID
            or parsed.get("engine") != ENGINE or parsed.get("data_type") != DATA_TYPE
            or parsed.get("geo") != GEO or parsed.get("date_range") != DATE_RANGE):
        raise ValueError("invalid Google Trends persistence contract")
    fetched_at = parsed.get("fetched_at")
    if not isinstance(fetched_at, datetime) or fetched_at.tzinfo is None:
        raise ValueError("Google Trends fetch timestamp is missing")
    provider_error_present = parsed.get("provider_error_present") is True
    effective_snapshot_status = (
        "PARTIAL" if provider_error_present or parsed.get("cache_state") == "CACHED"
        else snapshot_status
    )
    input_digest = hashlib.sha256(json.dumps({
        "queries": {query: keyword_ids_by_query[query] for query in sorted(keyword_ids_by_query)},
        "observations": {query: [(item.observed_at.isoformat(), item.index)
                                  for item in parsed["observations"].get(query, ())]
                         for query in sorted(keyword_ids_by_query)},
        "fetched_at": fetched_at.astimezone(timezone.utc).isoformat(),
        "parser_version": PARSER_VERSION,
        "provider_error_present": provider_error_present,
        "cache_state": parsed.get("cache_state"),
        "snapshot_status": effective_snapshot_status,
    }, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    observations, results = [], []
    for query, raw_keyword_ids in keyword_ids_by_query.items():
        keyword_ids = ([raw_keyword_ids] if isinstance(raw_keyword_ids, str)
                       else raw_keyword_ids)
        points = parsed.get("observations", {}).get(query)
        if (not isinstance(keyword_ids, list) or not keyword_ids
                or any(not isinstance(value, str) or not value for value in keyword_ids)
                or len(keyword_ids) != len(set(keyword_ids))
                or not isinstance(points, (list, tuple))):
            raise ValueError("invalid Google Trends keyword mapping")
        for keyword_id in keyword_ids:
            for point in points:
                observations.append((
                    keyword_id, SOURCE_ID, point.observed_at.date().isoformat(), GEO,
                    "web_search", "google_trends_us", METRIC, UNIT, "OBSERVED", point.index,
                    None, effective_snapshot_status, input_digest,
                ))
            result = build_interest_baseline(keyword_id, points)
            result["input_digest"] = hashlib.sha256(json.dumps(
                [input_digest, result["input_digest"], ALGORITHM_VERSION],
                separators=(",", ":"),
            ).encode()).hexdigest()
            if parsed.get("timeline_status") == "UNAVAILABLE":
                result["reason_code"] = (
                    "PROVIDER_PARTIAL_ERROR" if provider_error_present
                    else "TIMELINE_UNAVAILABLE"
                )
            if provider_error_present:
                result.update(status="INSUFFICIENT_BASELINE", value=None,
                              reason_code="PROVIDER_PARTIAL_ERROR")
            result.update({"query": query, "fetched_at": fetched_at.astimezone(timezone.utc).isoformat(),
                           "snapshot_status": effective_snapshot_status,
                           "provider_error_present": provider_error_present,
                           "provider_id": parsed["provider_id"],
                           "parser_version": PARSER_VERSION,
                           "timeline_status": parsed.get("timeline_status")})
            results.append((keyword_id, ALGORITHM_ID, ALGORITHM_VERSION,
                            result["status"], result["reason_code"], result["value"],
                            result["metric"], result["unit"], Jsonb(result),
                            result["input_digest"], fetched_at.astimezone(timezone.utc)))
    session.upsert_observations(observations)
    session.upsert_results(results)
    return {"observations": len(observations), "results": len(results),
            "available": sum(1 for row in results if row[3] == "AVAILABLE"),
            "insufficient": sum(1 for row in results if row[3] == "INSUFFICIENT_BASELINE")}


class GoogleTrendsInterestClient:
    """One bounded SerpApi request for up to five US historical timelines."""

    def __init__(self, key, *, transport, offline, policy=None, _construction_token=None):
        if (not isinstance(key, str) or not 8 <= len(key) <= 256
                or any(ord(char) < 33 or ord(char) > 126 for char in key)
                or type(offline) is not bool
                or offline and not isinstance(transport, httpx.MockTransport)
                or not offline and (type(transport) is not httpx.AsyncHTTPTransport
                    or _construction_token is not _LIVE_CONSTRUCTION)):
            raise ValueError("validated SerpApi credential and controlled transport required")
        self._key, self._transport, self.offline = key, transport, offline
        self._client = httpx.AsyncClient(transport=transport, follow_redirects=False,
                                         trust_env=False)
        self._policy = policy or HttpPolicy(
            connect_timeout_seconds=10, read_timeout_seconds=59,
            total_timeout_seconds=60, max_retries=0,
        )
        self._closed = False

    @classmethod
    def offline_fixture(cls, key, *, transport, **kwargs):
        return cls(key, transport=transport, offline=True, **kwargs)

    @classmethod
    async def controlled_network(cls, key, **kwargs):
        transport = httpx.AsyncHTTPTransport(verify=True, trust_env=False, retries=0)
        try:
            return cls(key, transport=transport, offline=False,
                       _construction_token=_LIVE_CONSTRUCTION, **kwargs)
        except BaseException:
            await transport.aclose()
            raise

    async def fetch(self, queries, *, fetched_at=None):
        if self._closed:
            raise RuntimeError("Google Trends interest client is closed")
        params = build_interest_params(queries)
        params["api_key"] = self._key
        response = await self._policy.get_bounded(
            self._client, source_capability(SOURCE_ID).endpoint,
            headers={"Accept": "application/json", "Accept-Encoding": "identity"}, params=params,
            max_response_bytes=_MAX_RESPONSE_BYTES,
        )
        if not 200 <= response.status_code < 300:
            raise RuntimeError(f"SERPAPI_HTTP_{response.status_code}")
        if response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise ValueError("Google Trends response content type is invalid")
        try:
            payload = json.loads(response.content.decode("utf-8", errors="strict"))
        except (UnicodeError, ValueError, RecursionError):
            raise ValueError("Google Trends response JSON is invalid") from None
        return parse_interest_over_time(
            payload, queries=queries,
            fetched_at=fetched_at or datetime.now(timezone.utc),
        )

    async def aclose(self):
        if not self._closed:
            self._closed = True
            await self._client.aclose()
            await self._transport.aclose()
