"""One Fetch for BigQuery bulk history and the current Google Trends RSS feed."""

from __future__ import annotations

import asyncio
import copy
import hashlib
from datetime import date, datetime, timezone

from app.algorithms.trend_state import classify_google_bulk_records
from app.analysis.keyword_identity import normalize_keyword_text
from app.jobs.public_admission import AdmissionDenied
from app.jobs.shared_cache import CacheGrant, CacheScope, SharedCache
from app.sources.catalog import GOOGLE_SOURCE_ID, source_capability
from app.sources.google_trends.rss_normalization import normalize_rss_candidates
from app.workers.guarded_attempt import GuardedAttemptRunner

BIGQUERY_TOP_SOURCE = "google_trends_top_terms"
BIGQUERY_RISING_SOURCE = "google_trends_top_rising_terms"
YOUTUBE_TRENDS_SOURCE = "google_trends_youtube_related"
INTEREST_METRIC = "relative_search_interest"
INTEREST_UNIT = "index_0_100"
PARSER_VERSION = "google-trends-bulk-v1"
LEGACY_PARSER_VERSIONS = ("google-trends-bulk-v1-algorithm-v2",)
_WEEK_FIELDS = (
    "source_id", "term", "week", "latest_week", "dma_count", "provider_row_count",
    "scored_dma_count", "ranked_dma_count", "mean_relative_interest",
    "min_relative_interest", "max_relative_interest", "mean_provider_rank",
    "best_provider_rank", "worst_provider_rank", "percent_gain_dma_count",
    "min_provider_percent_gain", "max_provider_percent_gain", "duplicate_rows",
    "conflicting_dma_observations", "current_dma_rows",
)
_DMA_FIELDS = (
    "dma_id", "dma_name", "score", "rank", "percent_gain", "provider_rows",
    "conflicting_duplicate",
)


class GoogleTrendsBulkHandler:
    def __init__(self, *, bigquery_adapter=None, rss_gateway=None,
                 runner: GuardedAttemptRunner | None = None,
                 cache: SharedCache | None = None, resolve_cache_grant=None,
                 policy_fingerprint: str | None = None,
                 utcnow=lambda: datetime.now(timezone.utc)):
        if ((cache is None) != (resolve_cache_grant is None)
                or resolve_cache_grant is not None and not callable(resolve_cache_grant)
                or cache is not None and not isinstance(cache, SharedCache)
                or cache is not None and policy_fingerprint is None
                or policy_fingerprint is not None and (
                    not isinstance(policy_fingerprint, str)
                    or len(policy_fingerprint) != 64
                    or any(char not in "0123456789abcdef" for char in policy_fingerprint)
                )):
            raise ValueError("a validated shared cache scope is required")
        self.bigquery_adapter = bigquery_adapter
        self.rss_gateway = rss_gateway
        self.runner = runner
        self.cache = cache
        self.resolve_cache_grant = resolve_cache_grant
        self.policy_fingerprint = policy_fingerprint
        self.utcnow = utcnow

    def __call_mode__(self):
        return "LIVE"

    async def __call__(self, context):
        if context.source_id != GOOGLE_SOURCE_ID:
            raise ValueError("Google Trends handler received a different source")
        if context.request_metadata.get("google_provider_scope") == "BIGQUERY_ONLY":
            saved = _saved_receipt(context.resume_snapshot)
            bigquery_result = saved.get("bigquery") if saved else None
            if not isinstance(bigquery_result, dict):
                context.heartbeat()
                bigquery_result = await self._fetch_bigquery(context)
                context.checkpoint({"google_bulk_receipt": {
                    "bigquery": _checkpoint_safe_result(bigquery_result),
                }})
            result = _combine(
                bigquery_result,
                {"status": "NOT_REQUESTED", "provider_request_count": 0,
                 "records": []},
                fetched_at=self.utcnow(),
            )
            result["status"] = ("SUCCESS" if bigquery_result.get("status") == "SUCCESS"
                                else "FAILED")
            result["coverage"]["provider_scope"] = "BIGQUERY_ONLY"
            for record in result.get("records", []):
                record["transport_id"] = "bigquery_rest"
            result["quality_flags"] = [
                flag for flag in result.get("quality_flags", [])
                if flag != "RSS_DATA_UNAVAILABLE"
            ]
            return result
        saved = _saved_receipt(context.resume_snapshot)
        if saved is not None and isinstance(saved.get("rss"), dict):
            result = _combine(saved["bigquery"], saved["rss"], fetched_at=self.utcnow())
            self._cache_result(result)
            return result
        cached = self._cached_result()
        if cached is not None:
            rss_coverage = (cached.get("coverage", {}).get("providers", {})
                            if isinstance(cached.get("coverage"), dict) else {})
            rss_status = (rss_coverage.get("google_trends_rss", {}).get("status")
                          if isinstance(rss_coverage, dict)
                          and isinstance(rss_coverage.get("google_trends_rss"), dict)
                          else None)
            if rss_status == "SUCCESS":
                return cached
            if context.request_metadata.get("cache_only") is True:
                return _failure("CACHE_ONLY_MISS")
            context.heartbeat()
            rss_result = await self._fetch_rss(context)
            result = _combine_cached_bigquery_with_rss(
                cached, rss_result, fetched_at=self.utcnow(),
            )
            self._cache_result(result)
            return result
        if context.request_metadata.get("cache_only") is True:
            return _failure("CACHE_ONLY_MISS")

        context.heartbeat()
        bigquery_result = saved.get("bigquery") if saved else None
        if not isinstance(bigquery_result, dict):
            bigquery_result = await self._fetch_bigquery(context)
            context.checkpoint({"google_bulk_receipt": {
                "bigquery": _checkpoint_safe_result(bigquery_result),
            }})
        rss_result = await self._fetch_rss(context)
        context.checkpoint({"google_bulk_receipt": {
            "bigquery": _checkpoint_safe_result(bigquery_result),
            "rss": rss_result,
        }})
        result = _combine(bigquery_result, rss_result, fetched_at=self.utcnow())
        self._cache_result(result)
        return result

    def _cache_scope(self, now, *, parser_version=PARSER_VERSION):
        if self.cache is None:
            return None, None
        grant = self.resolve_cache_grant(GOOGLE_SOURCE_ID, now)
        if (not isinstance(grant, CacheGrant) or grant.source_id != GOOGLE_SOURCE_ID
                or grant.allowed is not True):
            return None, None
        return CacheScope(
            source_id=GOOGLE_SOURCE_ID,
            provider_id=source_capability(GOOGLE_SOURCE_ID).provider_id,
            query="google-trends-bulk:US",
            plan_fingerprint=self.policy_fingerprint,
            market="US",
            language="en",
            window="bigquery-snapshot+rss",
            parser_version=parser_version,
            policy_version=grant.policy_version,
        ), grant

    def _cached_result(self):
        if self.cache is None:
            return None
        now = self.utcnow()
        try:
            scope, grant = self._cache_scope(now)
            if scope is None:
                return None
            candidates = [scope]
            candidates.extend(
                self._cache_scope(now, parser_version=version)[0]
                for version in LEGACY_PARSER_VERSIONS
            )
            cached = next((value for candidate in candidates
                           if candidate is not None
                           for value in [self.cache.get(candidate, grant=grant, now=now)]
                           if value.get("status") == "CACHED"), None)
        except Exception:
            return None
        payload = cached.get("payload") if isinstance(cached, dict) else None
        result = payload.get("result") if isinstance(payload, dict) else None
        records = result.get("records") if isinstance(result, dict) else None
        if (not isinstance(cached, dict)
                or cached.get("status") != "CACHED" or cached.get("origin") != "LIVE"
                or not isinstance(result, dict) or result.get("data_mode") != "LIVE"
                or result.get("status") not in {"SUCCESS", "PARTIAL"}
                or not _has_successful_bigquery(result)
                or not isinstance(records, list)
                or result.get("record_count") != len(records)):
            return None
        result = _reanalyze_cached_result(result)
        output = {**result, "delivery_state": "CACHED",
                  "provider_request_count": 0}
        coverage = dict(output.get("coverage", {}))
        coverage["cached_provider_request_count"] = coverage.get("provider_request_count", 0)
        coverage["provider_request_count"] = 0
        coverage["cache_state"] = "CACHED"
        providers = coverage.get("providers")
        if isinstance(providers, dict):
            coverage["providers"] = {
                provider: {
                    **details,
                    "cached_provider_request_count": details.get("provider_request_count", 0),
                    "provider_request_count": 0,
                } if isinstance(details, dict) else details
                for provider, details in providers.items()
            }
        output["coverage"] = coverage
        return output

    def _cache_result(self, result):
        if self.cache is None:
            return
        now = self.utcnow()
        try:
            scope, grant = self._cache_scope(now)
            if (scope is not None and result.get("data_mode") == "LIVE"
                    and result.get("status") in {"SUCCESS", "PARTIAL"}
                    and _has_successful_bigquery(result)):
                self.cache.put(
                    scope, grant=grant, origin="LIVE", payload={"result": result},
                    fetched_at=now, now=now,
                )
        except Exception:
            result.setdefault("quality_flags", []).append("SHARED_CACHE_WRITE_FAILED")

    async def _fetch_bigquery(self, context):
        if self.bigquery_adapter is None or self.runner is None:
            return {"status": "FAILED", "error_code": "BIGQUERY_CREDENTIALS_MISSING",
                    "provider_request_count": 0, "snapshot": None}
        attempt_id = hashlib.sha256(
            f"{context.job_id}:google-trends-bigquery-us".encode()
        ).hexdigest()

        def save_receipt(snapshot):
            context.checkpoint({"google_bulk_receipt": {
                "bigquery": _checkpoint_safe_result({
                    "status": "SUCCESS",
                    "provider_request_count": snapshot.provider_request_count,
                    "snapshot": snapshot,
                }),
            }})

        try:
            outcome = await self.runner.run(
                job_id=context.job_id, owner=context.owner, fence=context.fence,
                source_id=GOOGLE_SOURCE_ID, pool_name="google_bigquery",
                attempt_id=attempt_id, timeout_seconds=120,
                request=lambda: asyncio.to_thread(self.bigquery_adapter.fetch),
                before_settle=save_receipt,
            )
        except AdmissionDenied as error:
            failure = {"status": "FAILED", "error_code": f"BIGQUERY_{error.code}",
                       "provider_request_count": 0, "snapshot": None}
            diagnostic = error.diagnostic
            if (isinstance(diagnostic, dict)
                    and isinstance(diagnostic.get("source_id"), str)
                    and isinstance(diagnostic.get("blocked_buckets"), list)):
                failure["admission_diagnostic"] = diagnostic
            return failure
        except Exception:
            return {"status": "FAILED", "error_code": "BIGQUERY_ADMISSION_FAILED",
                    "provider_request_count": 0, "snapshot": None}
        if outcome.status != "COMPLETED" or outcome.value is None:
            failure = {"status": "FAILED", "error_code": f"BIGQUERY_{outcome.status}",
                       "provider_request_count": getattr(
                           self.bigquery_adapter, "last_request_count", None
                       ), "snapshot": None}
            if outcome.failure_phase:
                failure["failure_phase"] = outcome.failure_phase
            if outcome.failure_reason:
                failure["failure_reason"] = outcome.failure_reason
            if outcome.exception_class:
                failure["exception_class"] = outcome.exception_class
            if outcome.diagnostic_code:
                failure["error_code"] = outcome.diagnostic_code
            return failure
        snapshot = outcome.value
        return {"status": "SUCCESS", "provider_request_count": snapshot.provider_request_count,
                "snapshot": snapshot}

    async def _fetch_rss(self, context):
        if self.rss_gateway is None:
            return {"status": "NOT_CONFIGURED", "error_code": "RSS_NOT_CONFIGURED",
                    "provider_request_count": 0, "records": []}
        receipt = []

        def save_receipt(page_result):
            fetched_at = self.utcnow()
            if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
                raise ValueError("timezone-aware collection time is required")
            records = normalize_rss_candidates(page_result.page, fetched_at=fetched_at)
            receipt.append({
                "status": "PARTIAL" if page_result.page.rejected_record_count else "SUCCESS",
                "provider_request_count": 1,
                "records": records,
                "provider_record_count": page_result.page.provider_record_count,
                "rejected_record_count": page_result.page.rejected_record_count,
                "provider_data_at": (page_result.page.provider_data_at.isoformat()
                                     if page_result.page.provider_data_at else None),
                "fetched_at": fetched_at.astimezone(timezone.utc).isoformat(),
                "http_status": page_result.page.http_status,
            })

        try:
            await self.rss_gateway.fetch_page(
                job_id=context.job_id,
                owner=context.owner,
                fence=context.fence,
                attempt_id=hashlib.sha256(
                    f"{context.job_id}:google-trends-rss-us".encode()
                ).hexdigest(),
                timeout_seconds=15,
                on_page_receipt=save_receipt,
            )
        except Exception as error:
            code = getattr(error, "code", None)
            if not isinstance(code, str) or not code:
                code = "GOOGLE_RSS_REQUEST_FAILED"
            diagnostic = getattr(error, "diagnostic", None)
            started_at = getattr(self.rss_gateway, "last_provider_request_started_at", None)
            failure = {"status": "FAILED", "error_code": code,
                    "provider_request_count": (
                        int(started_at is not None) if hasattr(
                            self.rss_gateway, "last_provider_request_started_at"
                        ) else None
                    ), "records": []}
            if isinstance(diagnostic, dict):
                for key in ("phase", "http_status", "exception_class", "bytes_received",
                            "response_size_limit"):
                    value = diagnostic.get(key)
                    if value is not None:
                        failure[f"failure_{key}" if key == "phase" else key] = value
                reason = diagnostic.get("error_code")
                if isinstance(reason, str):
                    failure["failure_reason"] = reason
            return failure
        if not receipt:
            return {"status": "FAILED", "error_code": "GOOGLE_RSS_RECEIPT_MISSING",
                    "provider_request_count": 1, "records": []}
        return receipt[0]


def _saved_receipt(snapshot):
    progress = snapshot.get("progress") if isinstance(snapshot, dict) else None
    saved = progress.get("google_bulk_receipt") if isinstance(progress, dict) else None
    if not isinstance(saved, dict):
        return None
    bigquery = saved.get("bigquery")
    rss = saved.get("rss")
    if not isinstance(bigquery, dict):
        return None
    bigquery = dict(bigquery)
    if isinstance(bigquery.get("snapshot"), dict):
        try:
            bigquery["snapshot"] = _snapshot_from_payload(bigquery["snapshot"])
        except (KeyError, TypeError, ValueError):
            return None
    return {
        "bigquery": bigquery,
        "rss": rss if isinstance(rss, dict) else None,
    }


def _checkpoint_safe_result(result):
    snapshot = result.get("snapshot") if isinstance(result, dict) else None
    if snapshot is None:
        return result
    return {**result, "snapshot": _snapshot_to_payload(snapshot)}


def _snapshot_to_payload(snapshot):
    return {
        "refresh_date": snapshot.refresh_date.isoformat(),
        "observation_week": snapshot.observation_week.isoformat(),
        "week_fields": list(_WEEK_FIELDS),
        "dma_fields": list(_DMA_FIELDS),
        "rows": [[
            row[field].isoformat() if field in {"week", "latest_week"}
            else [[item.get(name) for name in _DMA_FIELDS]
                  for item in row[field]] if field == "current_dma_rows"
            else row.get(field)
            for field in _WEEK_FIELDS
        ] for row in snapshot.rows],
        "query_rows_received": snapshot.query_rows_received,
        "provider_rows_by_source": [list(row) for row in snapshot.provider_rows_by_source],
        "current_dma_records_by_source": [
            list(row) for row in snapshot.current_dma_records_by_source
        ],
        "unique_keywords_by_source": [list(row) for row in snapshot.unique_keywords_by_source],
        "dmas_by_source": [list(row) for row in snapshot.dmas_by_source],
        "bytes_processed": snapshot.bytes_processed,
        "provider_request_count": snapshot.provider_request_count,
        "cache_hit": snapshot.cache_hit,
    }


def _snapshot_from_payload(payload):
    from app.sources.google_trends.bigquery import BigQuerySnapshot

    if (not isinstance(payload, dict) or not isinstance(payload.get("rows"), list)
            or payload.get("week_fields") != list(_WEEK_FIELDS)
            or payload.get("dma_fields") != list(_DMA_FIELDS)):
        raise ValueError("invalid BigQuery receipt")
    rows = []
    for packed in payload["rows"]:
        if not isinstance(packed, list) or len(packed) != len(_WEEK_FIELDS):
            raise ValueError("invalid packed BigQuery week")
        row = dict(zip(_WEEK_FIELDS, packed))
        row["refresh_date"] = date.fromisoformat(payload["refresh_date"])
        row["week"] = date.fromisoformat(row["week"])
        row["latest_week"] = date.fromisoformat(row["latest_week"])
        current_dma_rows = row["current_dma_rows"]
        if not isinstance(current_dma_rows, list):
            raise ValueError("invalid packed DMA observations")
        if any(not isinstance(item, list) or len(item) != len(_DMA_FIELDS)
               for item in current_dma_rows):
            raise ValueError("invalid packed DMA observation")
        row["current_dma_rows"] = tuple(
            dict(zip(_DMA_FIELDS, item)) for item in current_dma_rows
        )
        rows.append(row)
    rows = tuple(rows)
    pairs = ("provider_rows_by_source", "current_dma_records_by_source",
             "unique_keywords_by_source", "dmas_by_source")
    return BigQuerySnapshot(
        refresh_date=date.fromisoformat(payload["refresh_date"]),
        observation_week=date.fromisoformat(payload["observation_week"]),
        rows=rows,
        query_rows_received=int(payload["query_rows_received"]),
        provider_rows_by_source=tuple(tuple(row) for row in payload[pairs[0]]),
        current_dma_records_by_source=tuple(tuple(row) for row in payload[pairs[1]]),
        unique_keywords_by_source=tuple(tuple(row) for row in payload[pairs[2]]),
        dmas_by_source=tuple(tuple(row) for row in payload[pairs[3]]),
        bytes_processed=int(payload["bytes_processed"]),
        provider_request_count=int(payload["provider_request_count"]),
        cache_hit=bool(payload["cache_hit"]),
    )


def _combine(bigquery_result, rss_result, *, fetched_at):
    records = {}
    snapshot = bigquery_result.get("snapshot")
    if bigquery_result.get("status") == "SUCCESS" and snapshot is not None:
        for row in snapshot.rows:
            source = row["source_id"]
            term = row["term"]
            keyword, normalized = _normalize_keyword(term)
            identity = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
            record = records.setdefault(identity, _new_record(keyword, identity, fetched_at))
            record["refresh_date"] = snapshot.refresh_date.isoformat()
            record["observation_week"] = snapshot.observation_week.isoformat()
            signal = record["google_trends_datasets"].setdefault(source, {
                "source_id": source,
                "metric": INTEREST_METRIC,
                "unit": INTEREST_UNIT,
                "refresh_date": row["refresh_date"].isoformat(),
                "latest_observation_week": row["latest_week"].isoformat(),
                "historical_weekly_scores": [],
                "current_dma_observations": [],
                "limitations": ["RELATIVE_INTEREST_NOT_SEARCH_VOLUME"],
            })
            history_value = {
                "week": row["week"].isoformat(),
                "mean_relative_interest": row["mean_relative_interest"],
                "min_relative_interest": row["min_relative_interest"],
                "max_relative_interest": row["max_relative_interest"],
                "scored_dma_count": row["scored_dma_count"],
                "dma_count": row["dma_count"],
                "mean_provider_rank": row["mean_provider_rank"],
                "best_provider_rank": row["best_provider_rank"],
                "worst_provider_rank": row["worst_provider_rank"],
                "min_provider_percent_gain": row["min_provider_percent_gain"],
                "max_provider_percent_gain": row["max_provider_percent_gain"],
                "duplicate_rows": row["duplicate_rows"],
                "conflicting_dma_observations": row["conflicting_dma_observations"],
            }
            signal["historical_weekly_scores"].append(history_value)
            if row["week"] == row["latest_week"]:
                signal["current_dma_observations"] = [
                    {**item, "observation_week": row["week"].isoformat(),
                     "geography": {"kind": "DMA", "id": item["dma_id"],
                                   "name": item["dma_name"]}}
                    for item in row["current_dma_rows"]
                ]
        for record in records.values():
            record["trend_clusters"] = []
            record["provider_ids"] = sorted(record["google_trends_datasets"])

    rss_records = rss_result.get("records", [])
    for rss_record in rss_records if isinstance(rss_records, list) else []:
        keyword, normalized = _normalize_keyword(rss_record.get("canonical_keyword"))
        identity = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        record = records.setdefault(identity, _new_record(keyword, identity, fetched_at))
        record["trend_clusters"].extend(rss_record.get("trend_clusters", []))
        record["google_trends_rss"] = {
            "source_url": "https://trends.google.com/trending/rss?geo=US",
            "region": "US",
            "language": "en",
            "provider_data_at": rss_record.get("provider_data_at"),
            "fetched_at": rss_record.get("fetched_at"),
            "trend_clusters": rss_record.get("trend_clusters", []),
            "limitations": ["LIMITED_FEED_SAMPLE", "TRAFFIC_BUCKET_NOT_SEARCH_VOLUME"],
        }
        record["provider_data_at"] = rss_record.get("provider_data_at")
        if "google_trends_rss" not in record["provider_ids"]:
            record["provider_ids"].append("google_trends_rss")

    provider_results = {
        "google_bigquery": _bigquery_coverage(bigquery_result, snapshot),
        "google_trends_rss": _rss_coverage(rss_result),
    }
    statuses = {item["status"] for item in provider_results.values()}
    if statuses == {"SUCCESS"}:
        status = "SUCCESS"
    elif statuses & {"SUCCESS", "PARTIAL"}:
        status = "PARTIAL"
    else:
        status = "FAILED"
    request_values = [item.get("provider_request_count")
                      for item in provider_results.values()]
    request_count = (sum(request_values) if all(
        type(value) is int and value >= 0 for value in request_values
    ) else None)
    normalized_records = sorted(
        records.values(), key=lambda item: item["canonical_keyword"].casefold()
    )
    if snapshot is not None:
        dma_population = max(
            dict(snapshot.dmas_by_source).values(), default=0
        )
        if dma_population:
            analyses = classify_google_bulk_records(
                normalized_records,
                observation_week=snapshot.observation_week,
                dma_population=dma_population,
            )
            for record in normalized_records:
                keyword = record["canonical_keyword"].casefold()
                record["trend_analyses"] = [
                    _json_safe_analysis(analysis)
                    for (source, candidate), analysis in analyses.items()
                    if candidate == keyword
                ]
    result = {
        "status": status,
        "data_mode": "LIVE",
        "delivery_state": "FRESH",
        "records": normalized_records,
        "record_count": len(records),
        "coverage": {
            "unique_keyword_count": len(records),
            "providers": provider_results,
        },
        "quality_flags": sorted({
            flag for result in provider_results.values()
            for flag in result.get("quality_flags", [])
        }),
    }
    if request_count is not None:
        result["provider_request_count"] = request_count
        result["coverage"]["provider_request_count"] = request_count
    return result


def _combine_cached_bigquery_with_rss(cached, rss_result, *, fetched_at):
    """Refresh RSS against a still-fresh BigQuery snapshot without another BQ request."""
    records = {
        record["canonical_keyword_identity"]: copy.deepcopy(record)
        for record in cached.get("records", [])
        if isinstance(record, dict)
        and isinstance(record.get("canonical_keyword_identity"), str)
    }
    for rss_record in rss_result.get("records", []):
        keyword, normalized = _normalize_keyword(rss_record.get("canonical_keyword"))
        identity = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        record = records.setdefault(identity, _new_record(keyword, identity, fetched_at))
        record["trend_clusters"].extend(rss_record.get("trend_clusters", []))
        record["google_trends_rss"] = {
            "source_url": "https://trends.google.com/trending/rss?geo=US",
            "region": "US",
            "language": "en",
            "provider_data_at": rss_record.get("provider_data_at"),
            "fetched_at": rss_record.get("fetched_at"),
            "trend_clusters": rss_record.get("trend_clusters", []),
            "limitations": ["LIMITED_FEED_SAMPLE", "TRAFFIC_BUCKET_NOT_SEARCH_VOLUME"],
        }
        record["provider_ids"] = list(dict.fromkeys(
            [*record.get("provider_ids", []), "google_trends_rss"]
        ))

    normalized_records = sorted(
        records.values(), key=lambda item: item["canonical_keyword"].casefold()
    )
    previous_coverage = cached.get("coverage")
    coverage = copy.deepcopy(previous_coverage) if isinstance(previous_coverage, dict) else {}
    providers = coverage.get("providers")
    providers = copy.deepcopy(providers) if isinstance(providers, dict) else {}
    bigquery = providers.get("google_bigquery")
    if isinstance(bigquery, dict):
        bigquery["delivery_state"] = "CACHED"
        bigquery["provider_request_count"] = 0
    rss_coverage = _rss_coverage(rss_result)
    rss_coverage["delivery_state"] = (
        "FRESH" if rss_result.get("status") in {"SUCCESS", "PARTIAL"}
        else "UNAVAILABLE"
    )
    providers["google_trends_rss"] = rss_coverage
    coverage["providers"] = providers
    rss_requests = rss_result.get("provider_request_count", 0)
    coverage["provider_request_count"] = rss_requests
    bq_status = bigquery.get("status") if isinstance(bigquery, dict) else None
    rss_status = rss_result.get("status")
    status = ("SUCCESS" if bq_status == "SUCCESS" and rss_status == "SUCCESS"
              else "PARTIAL" if bq_status == "SUCCESS"
              and rss_status in {"SUCCESS", "PARTIAL", "FAILED"} else "FAILED")
    flags = set(cached.get("quality_flags", []))
    if rss_status == "SUCCESS":
        flags.discard("RSS_DATA_UNAVAILABLE")
    flags.update(rss_coverage.get("quality_flags", []))
    return {
        "status": status,
        "data_mode": "LIVE",
        "delivery_state": ("FRESH" if rss_status in {"SUCCESS", "PARTIAL"}
                           else "CACHED"),
        "records": normalized_records,
        "record_count": len(normalized_records),
        "coverage": coverage,
        "quality_flags": sorted(flags),
        "provider_request_count": rss_requests,
    }


def _new_record(keyword, identity, fetched_at):
    timestamp = (fetched_at.astimezone(timezone.utc).isoformat()
                 if fetched_at.tzinfo is not None else fetched_at.replace(
                     tzinfo=timezone.utc).isoformat())
    return {
        "source_id": GOOGLE_SOURCE_ID,
        "data_source": "GOOGLE_TRENDS",
        "provider_id": "google_trends_public_bigquery",
        "transport_id": "bigquery_rest_and_trends_rss",
        "canonical_keyword": keyword,
        "display_keyword": keyword,
        "canonical_keyword_identity": identity,
        "project": "google_trends:US:en",
        "region": "US",
        "language": "en",
        "data_mode": "LIVE",
        "source_url": "https://trends.google.com/trends/",
        "refresh_date": None,
        "observation_week": None,
        "provider_data_at": None,
        "fetched_at": timestamp,
        "google_trends_datasets": {},
        "provider_ids": [],
        "trend_clusters": [],
    }


def _normalize_keyword(value):
    try:
        keyword, identity = normalize_keyword_text(value)
    except (TypeError, ValueError):
        raise ValueError("keyword is invalid") from None
    if len(keyword) > 256:
        raise ValueError("keyword is outside the bounded text contract")
    return keyword, identity


def _bigquery_coverage(result, snapshot):
    count = result.get("provider_request_count", 0)
    if result.get("status") != "SUCCESS" or snapshot is None:
        failed = {"status": result.get("status", "FAILED"),
                  "error_code": result.get("error_code", "BIGQUERY_UNAVAILABLE"),
                  "provider_request_count": count,
                  "quality_flags": ["BIGQUERY_DATA_UNAVAILABLE"]}
        for field in ("failure_phase", "failure_reason", "exception_class"):
            if isinstance(result.get(field), str):
                failed[field] = result[field]
        diagnostic = result.get("admission_diagnostic")
        if isinstance(diagnostic, dict):
            failed["admission_diagnostic"] = diagnostic
        return failed
    return {
        "status": "SUCCESS",
        "refresh_date": snapshot.refresh_date.isoformat(),
        "observation_week": snapshot.observation_week.isoformat(),
        "query_rows_received": snapshot.query_rows_received,
        "represented_provider_rows": dict(snapshot.provider_rows_by_source),
        "current_dma_records": dict(snapshot.current_dma_records_by_source),
        "unique_keywords": dict(snapshot.unique_keywords_by_source),
        "dma_coverage": dict(snapshot.dmas_by_source),
        "bytes_processed": snapshot.bytes_processed,
        "cache_hit": snapshot.cache_hit,
        "provider_request_count": count,
        "quality_flags": ["HISTORICAL_SCORE_NULLS_PRESERVED",
                           "HISTORY_AGGREGATED_BY_WEEK_AND_DMA_COVERAGE"],
    }


def _has_successful_bigquery(result):
    coverage = result.get("coverage") if isinstance(result, dict) else None
    providers = coverage.get("providers") if isinstance(coverage, dict) else None
    bigquery = providers.get("google_bigquery") if isinstance(providers, dict) else None
    return isinstance(bigquery, dict) and bigquery.get("status") == "SUCCESS"


def _reanalyze_cached_result(result):
    """Recompute derived trend labels from cached bulk history, without fetching."""
    records = result.get("records")
    if not isinstance(records, list):
        return result
    has_history = any(
        isinstance(record, dict)
        and isinstance(record.get("google_trends_datasets"), dict)
        and record["google_trends_datasets"]
        for record in records
    )
    if not has_history:
        return result

    week = _parse_date(result.get("observation_week"))
    if week is None:
        week = next((
            parsed for record in records if isinstance(record, dict)
            if (parsed := _parse_date(record.get("observation_week"))) is not None
        ), None)
    coverage = result.get("coverage")
    providers = coverage.get("providers") if isinstance(coverage, dict) else None
    bigquery = providers.get("google_bigquery") if isinstance(providers, dict) else None
    dma_coverage = bigquery.get("dma_coverage") if isinstance(bigquery, dict) else None
    populations = ([value for value in dma_coverage.values()
                    if type(value) is int and value > 0]
                   if isinstance(dma_coverage, dict) else [])
    population = max(populations, default=0)
    if week is None or type(population) is not int or population < 1:
        flags = result.get("quality_flags")
        flags = flags if isinstance(flags, list) else []
        return {**result, "quality_flags": sorted(
            set(flags + ["CACHED_TREND_REPLAY_INPUT_INCOMPLETE"])
        )}

    analyses = classify_google_bulk_records(
        records, observation_week=week, dma_population=population,
    )
    updated_records = []
    for record in records:
        if not isinstance(record, dict):
            updated_records.append(record)
            continue
        keyword = record.get("canonical_keyword")
        canonical = keyword.casefold() if isinstance(keyword, str) else ""
        updated_records.append({
            **record,
            "trend_analyses": [
                _json_safe_analysis(analysis)
                for (_source, candidate), analysis in analyses.items()
                if candidate == canonical
            ],
        })
    return {
        **result,
        "records": updated_records,
    }


def _json_safe_analysis(analysis):
    """Keep immutable tuple outputs JSON-safe in source checkpoint receipts."""
    if not isinstance(analysis, dict):
        return analysis
    return {
        key: list(value) if isinstance(value, tuple) else value
        for key, value in analysis.items()
    }


def _parse_date(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _rss_coverage(result):
    if result.get("status") == "NOT_REQUESTED":
        return {"status": "NOT_REQUESTED", "provider_request_count": 0,
                "provider_record_count": 0, "unique_keywords": 0,
                "rejected_record_count": 0, "quality_flags": []}
    coverage = {
        "status": result.get("status", "FAILED"),
        "error_code": result.get("error_code"),
        "provider_data_at": result.get("provider_data_at"),
        "fetched_at": result.get("fetched_at"),
        "provider_record_count": result.get("provider_record_count", 0),
        "unique_keywords": len({
            row.get("canonical_keyword_identity") for row in result.get("records", [])
            if isinstance(row, dict)
        }),
        "rejected_record_count": result.get("rejected_record_count", 0),
        "provider_request_count": result.get("provider_request_count", 0),
        "quality_flags": (["RSS_LIMITED_COVERAGE"]
                           if result.get("status") == "SUCCESS" else ["RSS_DATA_UNAVAILABLE"]),
    }
    for key in ("failure_phase", "failure_reason", "exception_class", "http_status",
                "bytes_received", "response_size_limit"):
        value = result.get(key)
        if value is not None:
            coverage[key] = value
    return coverage


def _failure(error_code):
    return {"status": "FAILED", "data_mode": "LIVE", "delivery_state": "UNAVAILABLE",
            "records": [], "record_count": 0, "provider_request_count": 0,
            "error_code": error_code,
            "coverage": {"provider_request_count": 0},
            "quality_flags": [error_code]}
