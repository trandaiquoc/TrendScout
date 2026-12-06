"""Normalize the current Google Trends RSS feed without SERP dependencies."""

from __future__ import annotations

from datetime import datetime, timezone


def normalize_rss_candidates(page, *, fetched_at: datetime) -> list[dict]:
    if (not isinstance(fetched_at, datetime) or fetched_at.tzinfo is None
            or fetched_at.utcoffset() is None):
        raise ValueError("timezone-aware fetch time is required")
    fetched = fetched_at.astimezone(timezone.utc).isoformat()
    groups = {}
    cluster_ids = {}
    for row in page.records:
        key = row["canonical_keyword_identity"]
        candidate = groups.get(key)
        if candidate is None:
            candidate = {
                key_name: row.get(key_name) for key_name in (
                    "source_id", "provider_id", "transport_id", "data_source",
                    "discovery_mode", "plan_id", "plan_version", "canonical_keyword",
                    "source_keyword_raw", "canonical_keyword_identity", "region", "language",
                    "time_window_hours", "provider_data_at", "provider_created_at", "source_url",
                    "delivery_state", "data_mode", "quality_flags",
                )
            }
            candidate["fetched_at"] = fetched
            candidate["trend_clusters"] = []
            groups[key] = candidate
            cluster_ids[key] = set()
        for cluster in row.get("trend_clusters", []):
            cluster_id = cluster.get("trend_cluster_id")
            if cluster_id in cluster_ids[key]:
                continue
            cluster_ids[key].add(cluster_id)
            candidate["trend_clusters"].append({
                **cluster,
                "parent_keyword_identity": key,
                "search_volume": None,
                "search_volume_semantics": cluster.get("search_volume_semantics")
                    or "RSS_APPROX_TRAFFIC_BUCKET",
                "increase_percentage": None,
                "categories": None,
                "related_queries": None,
            })
    output = list(groups.values())
    output.sort(key=lambda item: (item["canonical_keyword_identity"],
                                 item["canonical_keyword"].casefold()))
    return output
