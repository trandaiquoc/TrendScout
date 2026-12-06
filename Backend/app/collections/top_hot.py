"""Comparable, descriptive rankings for the latest Collection observations."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone

from app.retention.source_policy import source_evidence_timestamp_status
from app.sources.catalog import WIKIMEDIA_SOURCE_ID

ALGORITHM_ID = "collection-observed-volume-rank"
ALGORITHM_VERSION = "1.2.0"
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
    return None


def _trend_analysis_rows(record, evidence):
    analyses = evidence.get("trend_analyses")
    if not isinstance(analyses, list):
        return ()
    observation_week = evidence.get("observation_week")
    rows = []
    for analysis in analyses:
        if (not isinstance(analysis, dict)
                or not isinstance(analysis.get("source_id"), str)
                or not isinstance(analysis.get("metric"), str)
                or not isinstance(analysis.get("unit"), str)
                or not isinstance(analysis.get("algorithm_id"), str)
                or not isinstance(analysis.get("algorithm_version"), str)):
            continue
        score = _numeric(analysis.get("trend_score"))
        if score is not None and score > 100:
            score = None
        state = analysis.get("state")
        trend_valid = (analysis.get("status") == "COMPLETED"
                       and state in {"RISING", "FALLING", "STABLE", "SPIKE", "SEASONAL"}
                       and score is not None)
        hot_score = _numeric(analysis.get("computed_hot_score"))
        if hot_score is not None and hot_score > 100:
            hot_score = None
        hot_valid = (analysis.get("hot_status") in {"HOT", "NOT_HOT"}
                     and hot_score is not None)
        if not trend_valid and not hot_valid:
            continue
        current = _numeric(analysis.get("current_value"))
        popularity = _numeric(analysis.get("popularity_percentile"))
        labels = analysis.get("labels")
        if not isinstance(labels, list) and not isinstance(labels, tuple):
            labels = []
        rows.append({
            "keyword_id": record.get("id"),
            "keyword": record.get("keyword"),
            "source_id": analysis["source_id"],
            "metric": analysis["metric"],
            "unit": analysis["unit"],
            "observation_week": observation_week,
            "state": state,
            "trend_status": (state if trend_valid else
                             analysis.get("reason_code", "INSUFFICIENT_DATA")),
            "trend_direction": analysis.get("trend_direction"),
            "labels": [label for label in labels if isinstance(label, str)],
            "trend_score": score if trend_valid else None,
            "computed_hot_score": hot_score if hot_valid else None,
            "hot_status": analysis.get("hot_status") if hot_valid else None,
            "current_value": current,
            "popularity_percentile": popularity,
            "product_opportunity_score": analysis.get("product_opportunity_score"),
            "algorithm_id": analysis["algorithm_id"],
            "algorithm_version": analysis["algorithm_version"],
            "explanation": analysis.get("explanation"),
            "quality_flags": analysis.get("quality_flags", []),
        })
    return rows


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
    trend_cohorts = defaultdict(dict)
    hot_cohorts = defaultdict(dict)
    trend_failure_reasons = Counter()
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
        analyses = evidence.get("trend_analyses")
        for analysis in analyses if isinstance(analyses, list) else ():
            reason = analysis.get("reason_code") if isinstance(analysis, dict) else None
            if (isinstance(analysis, dict)
                    and analysis.get("status") == "INSUFFICIENT_DATA"
                    and isinstance(analysis.get("source_id"), str)
                    and isinstance(analysis.get("metric"), str)
                    and isinstance(analysis.get("unit"), str)
                    and isinstance(reason, str)
                    and reason.replace("_", "").isalnum()):
                trend_failure_reasons[reason] += 1
        for analysis in _trend_analysis_rows(record, evidence):
            if (analysis["keyword_id"] != keyword_id
                    or not isinstance(analysis["keyword"], str)
                    or analysis["observation_week"] != evidence.get("observation_week")):
                continue
            scope = (
                analysis["source_id"], analysis["metric"], analysis["unit"],
                analysis["observation_week"], analysis["algorithm_id"],
                analysis["algorithm_version"],
            )
            if analysis["computed_hot_score"] is not None:
                hot_cohorts[scope][keyword_id] = analysis
            if analysis["trend_score"] is not None:
                trend_cohorts[scope][keyword_id] = analysis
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

    hot_results = []
    for scope, members in sorted(hot_cohorts.items(), key=lambda item: str(item[0])):
        source, metric, unit, observation_week, algorithm_id, algorithm_version = scope
        hot = sorted(
            (item for item in members.values() if item["hot_status"] == "HOT"),
            key=lambda item: (-item["computed_hot_score"],
                              -(item["current_value"] or 0), item["keyword"].casefold()),
        )
        trend_scope = {
            "source_id": source, "metric": metric, "unit": unit,
            "observation_week": observation_week,
            "algorithm_id": algorithm_id, "algorithm_version": algorithm_version,
        }
        hot_results.append({
            "status": "AVAILABLE" if hot else "NO_HOT_KEYWORDS",
            "ranking_basis": "source_scoped_computed_hot_score_descending",
            "support_count": len(hot),
            "comparable_keyword_count": len(members),
            "scope": trend_scope,
            "items": [{"rank": index, **item}
                      for index, item in enumerate(hot[:TOP_KEYWORD_COUNT], start=1)],
        })

    trend_results = []
    for scope, members in sorted(trend_cohorts.items(), key=lambda item: str(item[0])):
        source, metric, unit, observation_week, algorithm_id, algorithm_version = scope
        comparable = sorted(members.values(), key=lambda item: (
            -item["trend_score"], item["keyword"].casefold(), item["keyword_id"],
        ))
        trending = [item for item in comparable
                    if item["state"] in {"RISING", "SPIKE", "SEASONAL"}]
        trend_scope = {
            "source_id": source, "metric": metric, "unit": unit,
            "observation_week": observation_week,
            "algorithm_id": algorithm_id, "algorithm_version": algorithm_version,
        }
        trend_results.append({
            "status": "AVAILABLE" if trending else "NO_TRENDING_KEYWORDS",
            "ranking_basis": "source_scoped_upward_trend_score_descending",
            "support_count": len(trending),
            "comparable_keyword_count": len(comparable),
            "state_counts": dict(sorted(Counter(
                item["state"] for item in comparable
            ).items())),
            "scope": trend_scope,
            "items": [{"rank": index, **item}
                      for index, item in enumerate(trending[:TOP_KEYWORD_COUNT], start=1)],
        })

    available = (any(item["status"] == "AVAILABLE" for item in results)
                 or any(item["status"] == "AVAILABLE" for item in hot_results)
                 or any(item["status"] == "AVAILABLE" for item in trend_results))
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
            "analyzed_keywords": len({
                keyword_id for members in trend_cohorts.values()
                for keyword_id in members
            }),
            "trend_ineligible_analyses": sum(trend_failure_reasons.values()),
            "trend_ineligible_reasons": dict(sorted(trend_failure_reasons.items())),
            "unrankable_keywords": len(eligible_ids - rankable_ids),
            "unrankable_reasons": dict(sorted(unrankable_reasons.items())),
        },
        "cohorts": results,
        "hot_cohorts": hot_results,
        "trend_cohorts": trend_results,
        "limitations": [
            "Ranks describe observed provider-reported volume within one matching source and snapshot scope.",
            "A single observation does not establish growth, demand, purchase intent, or a universal US trend.",
            "Country scope is the provider query or report scope; it does not prove the audience is located there.",
            "Provider coverage, approximate metrics, and source-specific audience limits still apply.",
        ],
    }
