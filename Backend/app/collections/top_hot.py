"""Comparable, descriptive rankings for the latest Collection observations."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone

from app.retention.source_policy import source_evidence_timestamp_status
from app.sources.catalog import BING_SOURCE_ID, GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID

ALGORITHM_ID = "collection-observed-volume-rank"
ALGORITHM_VERSION = "1.0.0"
MIN_COMPARABLE_SUPPORT = 3
TOP_KEYWORD_COUNT = 5


def _evidence(record):
    value = record.get("evidence")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return {}
    return value if isinstance(value, dict) else {}


def _numeric(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and number >= 0 else None


def _measurement(record, evidence):
    source = record.get("source")
    if source == WIKIMEDIA_SOURCE_ID:
        value = _numeric(evidence.get("views_ceil"))
        if value is not None:
            return "observed_pageviews", "approx_pageviews_upper_bound", value
    if source in {GOOGLE_SOURCE_ID, BING_SOURCE_ID}:
        value = _numeric(evidence.get("search_volume"))
        unit = evidence.get("search_volume_semantics") or evidence.get("search_volume_unit")
        if value is not None and isinstance(unit, str) and unit.strip():
            return "observed_search_volume", unit.strip()[:80], value
    return None


def build_collection_top_hot(records, *, collection_id, collection_name, generated_at=None):
    """Rank only within identical provider metric and observation scopes.

    A single observation can support a descriptive volume ranking. It cannot
    establish growth, so every cohort explicitly reports insufficient baseline.
    """
    if not isinstance(records, list):
        records = []
    now = generated_at or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("generated_at must be timezone-aware")
    cohorts = defaultdict(dict)
    rankable_ids = set()
    eligible_ids = set()
    unrankable_reasons = Counter()
    for record in records:
        if not isinstance(record, dict) or record.get("eligible") not in (True, 1):
            continue
        keyword_id = record.get("id")
        keyword = record.get("keyword")
        source = record.get("source")
        data_mode = record.get("data_mode")
        if not all(isinstance(value, str) and value for value in
                   (keyword_id, keyword, source, data_mode)):
            continue
        eligible_ids.add(keyword_id)
        evidence = _evidence(record)
        if evidence.get("snapshot_status") != "SUCCESS":
            unrankable_reasons["SNAPSHOT_NOT_SUCCESS"] += 1
            continue
        collected_at = evidence.get("fetched_at") or evidence.get("collected_at")
        if source_evidence_timestamp_status(source, collected_at, now=now) != "CURRENT":
            unrankable_reasons["EVIDENCE_NOT_CURRENT"] += 1
            continue
        measured = _measurement(record, evidence)
        if measured is None:
            unrankable_reasons["METRIC_NOT_AVAILABLE"] += 1
            continue
        metric, unit, value = measured
        observed_at = evidence.get("observation_date") or record.get("observed_at")
        if not isinstance(observed_at, str) or not observed_at:
            unrankable_reasons["OBSERVATION_DATE_UNAVAILABLE"] += 1
            continue
        scope = (
            source,
            data_mode,
            observed_at,
            str(evidence.get("project") or record.get("project") or ""),
            str(evidence.get("country_scope") or evidence.get("country") or ""),
            str(evidence.get("access") or ""),
            metric,
            unit,
        )
        current = cohorts[scope].get(keyword_id)
        candidate = {"keyword_id": keyword_id, "keyword": keyword,
                     "observed_value": value,
                     "evidence_id": evidence.get("evidence_id") or record.get("top_hot_evidence_id")}
        if current is None or value > current["observed_value"]:
            cohorts[scope][keyword_id] = candidate
            rankable_ids.add(keyword_id)

    results = []
    for scope, members in sorted(cohorts.items(), key=lambda item: item[0]):
        source, data_mode, observed_at, project, country, access, metric, unit = scope
        ranked = sorted(members.values(), key=lambda item: (
            -item["observed_value"], item["keyword"].casefold(), item["keyword_id"],
        ))
        support = len(ranked)
        results.append({
            "status": "AVAILABLE" if support >= MIN_COMPARABLE_SUPPORT
                      else "INSUFFICIENT_COMPARABLE_SUPPORT",
            "ranking_basis": "observed_volume_descending",
            "trend_status": "INSUFFICIENT_BASELINE",
            "support_count": support,
            "minimum_support": MIN_COMPARABLE_SUPPORT,
            "scope": {
                "source_id": source,
                "data_mode": data_mode,
                "observation_date": observed_at,
                "project": project or None,
                "country": country or None,
                "country_scope_basis": "provider_query_scope" if country else None,
                "access": access or None,
                "metric": metric,
                "unit": unit,
            },
            "items": [
                {"rank": index, **item}
                for index, item in enumerate(ranked[:TOP_KEYWORD_COUNT], start=1)
            ] if support >= MIN_COMPARABLE_SUPPORT else [],
        })

    available = any(item["status"] == "AVAILABLE" for item in results)
    return {
        "schema_version": "trendscout-collection-top-hot-v1",
        "collection_id": collection_id,
        "collection_name": collection_name,
        "generated_at": now.astimezone(timezone.utc).isoformat(),
        "algorithm": {"id": ALGORITHM_ID, "version": ALGORITHM_VERSION},
        "status": "AVAILABLE" if available else "INSUFFICIENT_COMPARABLE_SUPPORT",
        "trend_status": "INSUFFICIENT_BASELINE",
        "ranking_basis": "observed_volume_descending",
        "counts": {
            "eligible_keywords": len(eligible_ids),
            "rankable_keywords": len(rankable_ids),
            "unrankable_keywords": len(eligible_ids - rankable_ids),
            "unrankable_reasons": dict(sorted(unrankable_reasons.items())),
        },
        "cohorts": results,
        "limitations": [
            "Ranks describe observed provider-reported volume within one matching source and snapshot scope.",
            "A single observation does not establish growth, demand, purchase intent, or a universal US trend.",
            "Country scope is the provider query or report scope; it does not prove the audience is located there.",
            "Provider coverage, approximate metrics, and source-specific audience limits still apply.",
        ],
    }
