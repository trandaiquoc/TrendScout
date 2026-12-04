"""Fetch stored Google candidates' US 12-month Trends timelines with a quota reserve.

This script never performs discovery. It reads existing eligible Google candidate
rows, persists each successful five-query batch immediately, and reserves account
searches for the other SerpApi-backed source.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _emit(value):
    print(json.dumps(value, ensure_ascii=False, separators=(",", ":")), flush=True)


async def _account_snapshot(key):
    from app.sources.serpapi.account import SerpApiAccountClient

    client = await SerpApiAccountClient.controlled_network(key)
    try:
        return await client.fetch()
    finally:
        await client.aclose()


async def _run(max_requests, reserve, plan_only=False):
    from app.analysis.keyword_identity import normalize_keyword_text
    from app.collections.postgres_store import PostgresCollectionStore
    from app.local_environment import load_local_environment
    from app.sources.google_trends.interest_over_time import (
        ALGORITHM_ID,
        MAX_QUERIES,
        GoogleTrendsInterestClient,
        persist_interest_batch,
    )
    from app.sources.http_policy import HttpRequestFailure
    from app.sources.serpapi.errors import SerpApiError
    from app.storage.postgres_config import postgres_environment

    load_local_environment(BACKEND.parent / ".env")
    key = os.environ.get("SERPAPI_API_KEY", "")
    if not key.strip():
        _emit({"status": "BLOCKED", "error_code": "CREDENTIAL_NOT_CONFIGURED"})
        return 2
    environment = postgres_environment(os.environ, BACKEND.parent / ".env")
    store = PostgresCollectionStore(environment, schema="trendscout", data_mode_scope="LIVE")
    records = store.run_algorithm_analysis(
        lambda session: session.eligible_keywords(source="google_web_serp")
    )
    candidates = defaultdict(list)
    display_by_identity = {}
    for record in records:
        display, identity = normalize_keyword_text(record.get("keyword", ""))
        candidates[identity].append(record["id"])
        display_by_identity[identity] = display
    identifiers = [identifier for values in candidates.values() for identifier in values]
    digests = store.run_algorithm_analysis(lambda session: session.result_digests_for(identifiers))
    pending = [(identity, display_by_identity[identity], sorted(ids))
               for identity, ids in candidates.items()
               if not all(digests.get(identifier, {}).get(ALGORITHM_ID) for identifier in ids)]
    pending.sort(key=lambda row: (row[1].casefold(), row[0]))
    planned = (len(pending) + MAX_QUERIES - 1) // MAX_QUERIES
    if planned == 0:
        _emit({"status": "COMPLETED", "stored_candidates": len(identifiers),
               "pending_queries": 0, "requests": 0, "reason": "ALREADY_PERSISTED"})
        return 0
    try:
        quota = await _account_snapshot(key)
    except SerpApiError as exc:
        _emit({"status": "BLOCKED", "error_code": exc.code})
        return 2
    remaining = quota.monthly_remaining
    allowed = max(0, (remaining if remaining is not None else quota.total_remaining) - reserve)
    permitted = min(planned, max_requests, allowed)
    _emit({"status": "PLANNED", "stored_candidate_ids": len(identifiers),
           "unique_queries": len(pending), "planned_requests": planned,
           "account_remaining": remaining, "shared_source_reserve": reserve,
           "permitted_requests": permitted, "uncovered_queries": max(0, len(pending)-permitted*MAX_QUERIES)})
    if plan_only:
        return 0
    if permitted == 0:
        _emit({"status": "BLOCKED", "error_code": "QUOTA_RESERVE_PROTECTED"})
        return 2
    client = await GoogleTrendsInterestClient.controlled_network(key)
    succeeded = failed = observation_count = result_count = available = insufficient = 0
    try:
        for index in range(permitted):
            batch = pending[index * MAX_QUERIES:(index + 1) * MAX_QUERIES]
            queries = [row[1] for row in batch]
            query_ids = {row[1]: row[2] for row in batch}
            try:
                parsed = await client.fetch(queries, fetched_at=datetime.now(timezone.utc))
                counts = store.run_algorithm_analysis(
                    lambda session, ids=query_ids, payload=parsed:
                        persist_interest_batch(session, ids, payload)
                )
                succeeded += 1
                observation_count += counts["observations"]
                result_count += counts["results"]
                available += counts["available"]
                insufficient += counts["insufficient"]
                _emit({"batch": index + 1, "status": "PERSISTED",
                       "queries": len(queries), **counts})
            except Exception as exc:
                failed += 1
                code = exc.code if isinstance(exc, SerpApiError) else type(exc).__name__
                diagnostic = getattr(exc, "diagnostic", None)
                details = {}
                if isinstance(exc, HttpRequestFailure) and diagnostic is not None:
                    details = {"transport_phase": diagnostic.phase,
                               "http_status": diagnostic.http_status,
                               "exception_class": diagnostic.exception_class,
                               "bytes_received": diagnostic.bytes_received}
                _emit({"batch": index + 1, "status": "FAILED",
                       "error_code": str(code)[:64],
                       "reason": str(exc)[:96] if isinstance(exc, ValueError) else None,
                       **details})
                break
    finally:
        await client.aclose()
    final = {"status": "COMPLETED" if failed == 0 and succeeded == planned else "PARTIAL",
             "requests_succeeded": succeeded, "requests_failed": failed,
             "requests_planned": planned, "requests_permitted": permitted,
             "observations_persisted": observation_count,
             "algorithm_results_persisted": result_count,
             "available_results": available, "insufficient_baseline_results": insufficient,
             "reserve_remaining_at_plan": reserve}
    _emit(final)
    return 0 if final["status"] == "COMPLETED" else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-requests", type=int, default=98)
    parser.add_argument("--reserve", type=int, default=46)
    parser.add_argument("--plan-only", action="store_true")
    args = parser.parse_args(argv)
    if not 1 <= args.max_requests <= 98 or not 1 <= args.reserve <= 1000:
        parser.error("max requests must be 1..98 and reserve must be at least 1")
    try:
        return asyncio.run(_run(args.max_requests, args.reserve, args.plan_only))
    except Exception as exc:
        _emit({"status": "FAILED", "error_code": type(exc).__name__})
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
