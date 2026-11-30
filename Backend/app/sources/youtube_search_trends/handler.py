"""Durable per-seed orchestration for billable DataForSEO Trends requests."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Callable

import httpx

from app.sources.youtube_search_trends.client import (
    DATAFORSEO_PROVIDER_ID,
    YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
    DataForSEOYouTubeTrendsClient,
    YouTubeTrendsRequest,
)
from app.sources.youtube_search_trends.models import (
    YouTubeRelatedQuery,
    YouTubeTrendsResult,
    parse_related_query_response,
)

_MAX_SEEDS_PER_FETCH = 20


class DataForSEOYouTubeTrendsHandler:
    """Fetch bounded saved seeds and checkpoint each billable result exactly once."""

    def __init__(self, *, client: DataForSEOYouTubeTrendsClient,
                 seed_provider: Callable, utcnow: Callable[[], datetime] =
                 lambda: datetime.now(timezone.utc), max_seeds: int = _MAX_SEEDS_PER_FETCH):
        if (not isinstance(client, DataForSEOYouTubeTrendsClient)
                or not callable(seed_provider) or not callable(utcnow)
                or type(max_seeds) is not int or not 1 <= max_seeds <= 100):
            raise ValueError("DataForSEO client, seed provider and bounded request plan required")
        self.client = client
        self.seed_provider = seed_provider
        self.utcnow = utcnow
        self.max_seeds = max_seeds

    def __call_mode__(self):
        return "LIVE"

    async def __call__(self, context):
        seeds = self.seed_provider(context)
        if not isinstance(seeds, (tuple, list)) or any(
                not isinstance(seed, YouTubeTrendsRequest) for seed in seeds):
            raise ValueError("saved YouTube Trends seed requests are unavailable")
        if len(seeds) > self.max_seeds:
            seeds = seeds[:self.max_seeds]
        if len({seed.seed_keyword_id or seed.seed.casefold() for seed in seeds}) != len(seeds):
            raise ValueError("duplicate YouTube Trends seeds are not allowed")
        if not seeds:
            return {
                "source_id": YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
                "status": "UNAVAILABLE",
                "data_mode": "LIVE",
                "records": [],
                "record_count": 0,
                "delivery_state": "UNAVAILABLE",
                "provider_request_count": 0,
                "error_code": "NO_SAVED_SEEDS",
                "coverage": {
                    "provider_id": DATAFORSEO_PROVIDER_ID,
                    "provider_request_count": 0,
                    "planned_seed_count": 0,
                    "successful_seed_count": 0,
                    "errors": [],
                    "provider": "DataForSEO Google Trends",
                    "property": "youtube",
                    "country": "US",
                },
            }

        progress = (context.resume_snapshot or {}).get("progress", {})
        saved = progress.get("youtube_search_trends") if isinstance(progress, dict) else None
        completed = {}
        uncertain = set()
        if isinstance(saved, dict) and isinstance(saved.get("completed"), dict):
            completed = dict(saved["completed"])
        if isinstance(saved, dict) and isinstance(saved.get("uncertain_seed_digests"), list):
            uncertain = {item for item in saved["uncertain_seed_digests"]
                         if isinstance(item, str)}

        results: list[YouTubeTrendsResult] = []
        errors = []
        attempted = 0
        for seed in seeds:
            context.heartbeat()
            seed_digest = hashlib.sha256(json.dumps(
                [seed.seed_keyword_id, seed.seed_source_id, seed.seed, seed.seed_origin],
                ensure_ascii=False, separators=(",", ":"),
            ).encode("utf-8")).hexdigest()
            saved_result = completed.get(seed_digest)
            if isinstance(saved_result, dict):
                try:
                    results.append(_restore_result(saved_result))
                except (TypeError, ValueError, KeyError):
                    errors.append({"seed_digest": seed_digest,
                                   "error_code": "INVALID_SAVED_PROVIDER_RESULT"})
                continue
            if seed_digest in uncertain:
                errors.append({"seed_digest": seed_digest,
                               "error_code": "PROVIDER_RESULT_UNKNOWN_NO_REPLAY"})
                continue

            # Mark the request before network I/O: after a worker crash, do not
            # risk charging for the same seed again when the result is unknown.
            uncertain.add(seed_digest)
            checkpoint = {
                "completed": completed,
                "uncertain_seed_digests": sorted(uncertain),
            }
            context.checkpoint({"youtube_search_trends": checkpoint})
            attempted += 1
            try:
                response = await self.client.related_queries(seed)
                result = parse_related_query_response(
                    response, seed, fetched_at=self.utcnow()
                )
            except (httpx.HTTPError, ValueError) as error:
                errors.append({"seed_digest": seed_digest,
                               "error_code": ("HTTP_REQUEST_FAILED" if isinstance(error, httpx.HTTPError)
                                              else "INVALID_PROVIDER_RESPONSE")})
                # A timeout or malformed response can follow a completed paid
                # request. Leave the seed uncertain; a later Fetch may retry.
                context.checkpoint({"youtube_search_trends": {
                    "completed": completed,
                    "uncertain_seed_digests": sorted(uncertain),
                }})
                continue

            completed[seed_digest] = _result_dict(result)
            uncertain.discard(seed_digest)
            results.append(result)
            context.checkpoint({"youtube_search_trends": {
                "completed": completed,
                "uncertain_seed_digests": sorted(uncertain),
            }})

        records = [record for result in results for record in _records(result)]
        record_count = len(records)
        provider_request_count = attempted
        all_completed = len(completed) >= len(seeds)
        status = "SUCCESS" if all_completed and not errors else (
            "PARTIAL" if completed or errors else "FAILED"
        )
        return {
            "source_id": YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
            "status": status,
            "data_mode": "LIVE",
            "records": records,
            "record_count": record_count,
            "delivery_state": "FRESH" if results else "UNAVAILABLE",
            "error_code": errors[0]["error_code"] if errors else None,
            "coverage": {
                "provider_id": DATAFORSEO_PROVIDER_ID,
                "provider_method": "google_trends_queries_list",
                "seed_scopes": [{
                    "seed_keyword_id": seed.seed_keyword_id,
                    "seed_source_id": seed.seed_source_id,
                    "seed_query": seed.seed,
                    "seed_origin": seed.seed_origin,
                    "market": "US",
                    "property": "youtube",
                } for seed in seeds],
                "provider_request_count": provider_request_count,
                "planned_seed_count": len(seeds),
                "successful_seed_count": len(results),
                "uncertain_seed_count": len(uncertain),
                "failed_seed_count": len(errors),
                "reported_cost_usd": sum(
                    result.reported_cost_usd for result in results
                    if result.reported_cost_usd is not None
                ),
                "errors": errors,
                "provider": "DataForSEO Google Trends",
                "property": "youtube",
                "country": "US",
                "language": "en",
            },
        }


def _result_dict(result: YouTubeTrendsResult) -> dict:
    return {
        "seed": result.seed,
        "seed_keyword_id": result.seed_keyword_id,
        "seed_source_id": result.seed_source_id,
        "seed_origin": result.seed_origin,
        "observed_at": result.observed_at.isoformat(),
        "fetched_at": result.fetched_at.isoformat(),
        "reported_cost_usd": result.reported_cost_usd,
        "rejected_count": result.rejected_count,
        "queries": [
            {
                "keyword": query.keyword,
                "keyword_identity": query.keyword_identity,
                "seed": query.seed,
                "seed_keyword_id": query.seed_keyword_id,
                "seed_source_id": query.seed_source_id,
                "seed_origin": query.seed_origin,
                "discovery_method": query.discovery_method,
                "top_relative_value": query.top_relative_value,
                "rising_percentage": query.rising_percentage,
            }
            for query in result.queries
        ],
    }


def _restore_result(saved: dict) -> YouTubeTrendsResult:
    """Restore a checkpointed response without another billable provider call."""
    observed = datetime.fromisoformat(saved["observed_at"])
    fetched = datetime.fromisoformat(saved["fetched_at"])
    if (observed.tzinfo is None or observed.utcoffset() is None
            or fetched.tzinfo is None or fetched.utcoffset() is None
            or not isinstance(saved.get("queries"), list)):
        raise ValueError("invalid saved provider result")
    queries = tuple(YouTubeRelatedQuery(**row) for row in saved["queries"]
                    if isinstance(row, dict))
    if len(queries) != len(saved["queries"]):
        raise ValueError("invalid saved related query")
    result = YouTubeTrendsResult(
        source_id=YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
        provider_id=DATAFORSEO_PROVIDER_ID,
        data_mode="LIVE",
        market_evidence="US_COUNTRY_SCOPED",
        property="youtube",
        seed=saved["seed"],
        seed_keyword_id=saved.get("seed_keyword_id"),
        seed_source_id=saved.get("seed_source_id"),
        seed_origin=saved["seed_origin"],
        observed_at=observed,
        fetched_at=fetched,
        parser_version="dataforseo-youtube-trends-v1",
        queries=queries,
        rejected_count=saved["rejected_count"],
        reported_cost_usd=saved.get("reported_cost_usd"),
        request_count=1,
        limitations=(
            "Google Trends reports relative interest, not absolute query volume.",
            "Discovery is seeded; returned query candidates retain their seed lineage.",
            "US country scope is not evidence of searcher residence or purchase intent.",
        ),
    )
    return result


def _records(result: YouTubeTrendsResult) -> list[dict]:
    records = []
    for query in result.queries:
        records.append({
            "source_id": result.source_id,
            "provider_id": result.provider_id,
            "keyword_extraction_mode": "DIRECT_KEYWORD",
            "source_record_id": query.keyword_identity,
            "canonical_keyword": query.keyword,
            "canonical_keyword_identity": query.keyword_identity,
            "project": "youtube_search_trends:US:en",
            "scope": "youtube-search-trends:US:en:related-queries",
            "country_scope": "US",
            "property": "youtube",
            "data_source": "GOOGLE_TRENDS_YOUTUBE_SEARCH",
            "discovery_method": query.discovery_method,
            "seed_query": query.seed,
            "seed_keyword_id": query.seed_keyword_id,
            "seed_source_id": query.seed_source_id,
            "seed_origin": query.seed_origin,
            "metric_value": query.top_relative_value,
            "source_metric_name": "google_trends_relative_interest",
            "source_metric_unit": "relative index 0-100",
            "relative_interest_0_to_100": query.top_relative_value,
            "provider_rising_percentage": query.rising_percentage,
            "data_mode": result.data_mode,
            "market_evidence": result.market_evidence,
            "geography": {"field": "country_scope", "value": "US"},
            "observed_at": result.observed_at.isoformat(),
            "fetched_at": result.fetched_at.isoformat(),
            "query_scope": {
                "provider_id": result.provider_id,
                "transport_id": "dataforseo",
                "data_source": "GOOGLE_TRENDS_YOUTUBE_SEARCH",
                "discovery_mode": query.discovery_method,
                "evidence_kind": "search_interest",
                "seed_keyword_id": query.seed_keyword_id,
                "seed_source_id": query.seed_source_id,
                "seed_query": query.seed,
                "seed_origin": query.seed_origin,
                "market": "US",
                "language": "en",
                "property": "youtube",
                "parser_version": result.parser_version,
            },
            "evidence": {
                "provider_id": result.provider_id,
                "data_source": "GOOGLE_TRENDS_YOUTUBE_SEARCH",
                "market_evidence": result.market_evidence,
                "query_scope": {
                    "data_source": "GOOGLE_TRENDS_YOUTUBE_SEARCH",
                    "property": "youtube",
                    "market": "US",
                    "language": "en",
                    "discovery_method": query.discovery_method,
                    "seed_keyword_id": query.seed_keyword_id,
                    "seed_source_id": query.seed_source_id,
                    "seed_query": query.seed,
                    "seed_origin": query.seed_origin,
                },
                "fetched_at": result.fetched_at.isoformat(),
                "observed_at": result.observed_at.isoformat(),
                "keyword": query.keyword,
                "seed": query.seed,
                "seed_keyword_id": query.seed_keyword_id,
                "seed_source_id": query.seed_source_id,
                "seed_origin": query.seed_origin,
                "discovery_method": query.discovery_method,
                "property": "youtube",
                "country": "US",
                "relative_interest_0_to_100": query.top_relative_value,
                "provider_rising_percentage": query.rising_percentage,
                "metric_semantics": {
                    "relative_interest_0_to_100": "Google Trends relative popularity, not absolute query volume.",
                    "provider_rising_percentage": "Provider-reported increase, not computed by TrendScout.",
                },
            },
        })
    return records
