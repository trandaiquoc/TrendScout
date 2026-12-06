"""Bulk access to Google's public, DMA-scoped Trends tables."""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from google.auth.transport.requests import AuthorizedSession
from google.oauth2 import service_account

TABLES = {
    "google_trends_top_terms": "top_terms",
    "google_trends_top_rising_terms": "top_rising_terms",
}
PUBLIC_DATASET = "bigquery-public-data.google_trends"
MAX_BYTES_BILLED_PER_QUERY = 1_000_000_000
PARTITION_QUERY = f"""
SELECT table_name, MAX(partition_id) AS latest_partition_id
FROM `{PUBLIC_DATASET}.INFORMATION_SCHEMA.PARTITIONS`
WHERE table_name IN ('top_terms', 'top_rising_terms')
  AND partition_id IS NOT NULL
GROUP BY table_name
"""


class BigQueryError(RuntimeError):
    """A safe, non-secret BigQuery access or response error."""

    def __init__(self, code: str):
        if not isinstance(code, str) or not re.fullmatch(r"BIGQUERY_[A-Z0-9_]{1,72}", code):
            code = "BIGQUERY_PROVIDER_ERROR"
        self.safe_diagnostic_code = code
        super().__init__(code)


@dataclass(frozen=True)
class BigQuerySnapshot:
    refresh_date: date
    observation_week: date
    rows: tuple[dict[str, Any], ...]
    query_rows_received: int
    provider_rows_by_source: tuple[tuple[str, int], ...]
    current_dma_records_by_source: tuple[tuple[str, int], ...]
    unique_keywords_by_source: tuple[tuple[str, int], ...]
    dmas_by_source: tuple[tuple[str, int], ...]
    bytes_processed: int
    provider_request_count: int
    cache_hit: bool


def _snapshot_sql(refresh_date: date) -> str:
    """Build a partition-pruned, compact query for one verified partition."""
    if type(refresh_date) is not date:
        raise ValueError("A concrete BigQuery refresh date is required")
    day = refresh_date.isoformat()
    return f"""
WITH raw AS (
  SELECT 'google_trends_top_terms' AS source_id, refresh_date, term, dma_id,
         dma_name, week, score, rank, CAST(NULL AS INT64) AS percent_gain
  FROM `{PUBLIC_DATASET}.top_terms`
  WHERE refresh_date = DATE '{day}'
  UNION ALL
  SELECT 'google_trends_top_rising_terms' AS source_id, refresh_date, term,
         dma_id, dma_name, week, score, rank, percent_gain
  FROM `{PUBLIC_DATASET}.top_rising_terms`
  WHERE refresh_date = DATE '{day}'
), dma_week AS (
  SELECT source_id, refresh_date, term, week, dma_id,
         ANY_VALUE(dma_name) AS dma_name,
         COUNT(*) AS provider_rows,
         IF(COUNT(DISTINCT score) = 1 AND COUNTIF(score IS NULL) = 0,
            MAX(score), NULL) AS score,
         IF(COUNT(DISTINCT rank) = 1 AND COUNTIF(rank IS NULL) = 0,
            MAX(rank), NULL) AS rank,
         IF(COUNT(DISTINCT percent_gain) = 1
              AND COUNTIF(percent_gain IS NULL) = 0,
            MAX(percent_gain), NULL) AS percent_gain,
         COUNT(DISTINCT score) > 1 OR COUNT(DISTINCT rank) > 1
           OR COUNT(DISTINCT percent_gain) > 1
           OR (COUNTIF(score IS NULL) > 0 AND COUNTIF(score IS NOT NULL) > 0)
           OR (COUNTIF(rank IS NULL) > 0 AND COUNTIF(rank IS NOT NULL) > 0)
           OR (COUNTIF(percent_gain IS NULL) > 0
               AND COUNTIF(percent_gain IS NOT NULL) > 0)
           AS conflicting_duplicate,
         COUNT(*) - 1 AS duplicate_rows
  FROM raw
  GROUP BY source_id, refresh_date, term, week, dma_id
), dated AS (
  SELECT *, MAX(week) OVER (PARTITION BY source_id) AS latest_week
  FROM dma_week
), weekly AS (
  SELECT source_id, refresh_date, term, week,
         MAX(latest_week) AS latest_week,
         COUNT(*) AS dma_count,
         SUM(provider_rows) AS provider_row_count,
         COUNTIF(score IS NOT NULL) AS scored_dma_count,
         COUNTIF(rank IS NOT NULL) AS ranked_dma_count,
         AVG(score) AS mean_relative_interest,
         MIN(score) AS min_relative_interest,
         MAX(score) AS max_relative_interest,
         AVG(rank) AS mean_provider_rank,
         MIN(rank) AS best_provider_rank,
         MAX(rank) AS worst_provider_rank,
         COUNTIF(percent_gain IS NOT NULL) AS percent_gain_dma_count,
         MIN(percent_gain) AS min_provider_percent_gain,
         MAX(percent_gain) AS max_provider_percent_gain,
         SUM(duplicate_rows) AS duplicate_rows,
         COUNTIF(conflicting_duplicate) AS conflicting_dma_observations,
         TO_JSON_STRING(ARRAY_AGG(
           IF(week = latest_week,
             STRUCT(dma_id, dma_name, score, rank, percent_gain,
                    provider_rows, conflicting_duplicate), NULL)
           IGNORE NULLS ORDER BY dma_id
         )) AS current_dma_json
  FROM dated
  GROUP BY source_id, refresh_date, term, week
)
SELECT * FROM weekly ORDER BY source_id, term, week
"""


class BigQueryPublicTrendsAdapter:
    """Fetch one current BigQuery snapshot with history compacted in SQL."""

    def __init__(self, project_id: str, session, *, timeout_seconds: int = 60):
        if (not isinstance(project_id, str)
                or not re.fullmatch(r"(?:[a-z][a-z0-9-]{4,61}[a-z0-9]|[0-9]{6,20})",
                                    project_id.strip())
                or type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 120):
            raise ValueError("BigQuery billing project is required")
        self.project_id = project_id.strip()
        self.session = session
        self.timeout_seconds = timeout_seconds
        self._last_request_count = 0

    @property
    def last_request_count(self):
        return self._last_request_count

    @classmethod
    def from_environment(cls, environment):
        project_id = environment.get("GOOGLE_BIGQUERY_PROJECT_ID", "").strip()
        encoded = environment.get("GOOGLE_BIGQUERY_CREDENTIALS_BASE64", "")
        if not project_id or not encoded:
            raise BigQueryError("BIGQUERY_CREDENTIALS_MISSING")
        try:
            info = json.loads(base64.b64decode(encoded, validate=True))
            credentials = service_account.Credentials.from_service_account_info(
                info,
                scopes=["https://www.googleapis.com/auth/cloud-platform"],
            )
        except Exception as exc:
            raise BigQueryError("BIGQUERY_CREDENTIALS_INVALID") from exc
        return cls(project_id, AuthorizedSession(credentials))

    def fetch(self) -> BigQuerySnapshot:
        self._last_request_count = 0
        partitions = self._query(PARTITION_QUERY)
        latest = {}
        for row in partitions.rows:
            table = row.get("table_name")
            partition = row.get("latest_partition_id")
            if table in TABLES.values() and isinstance(partition, str):
                if not re.fullmatch(r"\d{8}", partition):
                    raise BigQueryError("BIGQUERY_PARTITION_ID_INVALID")
                latest[table] = date.fromisoformat(
                    f"{partition[:4]}-{partition[4:6]}-{partition[6:8]}"
                )
        if set(latest) != set(TABLES.values()):
            raise BigQueryError("BIGQUERY_LATEST_PARTITION_MISSING")
        if len(set(latest.values())) != 1:
            raise BigQueryError("BIGQUERY_SNAPSHOT_DATES_MISMATCH")

        refresh_date = next(iter(latest.values()))
        result = self._query(_snapshot_sql(refresh_date))
        rows = tuple(self._decode_weekly_row(row) for row in result.rows)
        current_weeks = {row["latest_week"] for row in rows}
        if len(current_weeks) != 1:
            raise BigQueryError("BIGQUERY_OBSERVATION_WEEKS_MISMATCH")
        observation_week = next(iter(current_weeks))
        by_source = {source: [row for row in rows if row["source_id"] == source]
                     for source in TABLES}
        if any(not values for values in by_source.values()):
            raise BigQueryError("BIGQUERY_SOURCE_SNAPSHOT_EMPTY")
        current_dma_records = tuple((source, sum(row["dma_count"] for row in values
                                     if row["week"] == row["latest_week"]))
                        for source, values in by_source.items())
        provider_rows = tuple((source, sum(row["provider_row_count"] for row in values))
                              for source, values in by_source.items())
        keywords = tuple((source, len({row["term"] for row in values
                                      if row["week"] == row["latest_week"]}))
                         for source, values in by_source.items())
        dmas = tuple((source, len({dma["dma_id"] for row in values
                                  for dma in row["current_dma_rows"]}))
                     for source, values in by_source.items())
        return BigQuerySnapshot(
            refresh_date=refresh_date,
            observation_week=observation_week,
            rows=rows,
            query_rows_received=len(rows),
            provider_rows_by_source=provider_rows,
            current_dma_records_by_source=current_dma_records,
            unique_keywords_by_source=keywords,
            dmas_by_source=dmas,
            bytes_processed=partitions.bytes_processed + result.bytes_processed,
            provider_request_count=partitions.request_count + result.request_count,
            cache_hit=result.cache_hit,
        )

    def _query(self, sql: str):
        endpoint = (
            "https://bigquery.googleapis.com/bigquery/v2/projects/"
            f"{self.project_id}/queries"
        )
        response = self.session.post(
            endpoint,
            json={"query": sql, "useLegacySql": False, "location": "US",
                  "maxResults": 10_000,
                  "maximumBytesBilled": str(MAX_BYTES_BILLED_PER_QUERY),
                  "timeoutMs": self.timeout_seconds * 1000},
            timeout=self.timeout_seconds,
            allow_redirects=False,
        )
        self._last_request_count += 1
        if response.status_code != 200:
            raise BigQueryError(f"BIGQUERY_HTTP_{response.status_code}")
        payload = response.json()
        if payload.get("errors") or not payload.get("jobComplete", False):
            raise BigQueryError("BIGQUERY_QUERY_INCOMPLETE")
        job_id = payload.get("jobReference", {}).get("jobId")
        pages = list(payload.get("rows", []))
        request_count = 1
        page_token = payload.get("pageToken")
        while page_token:
            if not job_id:
                raise BigQueryError("BIGQUERY_JOB_ID_MISSING")
            url = f"{endpoint}/{job_id}"
            page = self.session.get(
                url, params={"location": "US", "pageToken": page_token,
                             "maxResults": 10_000}, timeout=self.timeout_seconds,
                allow_redirects=False,
            )
            self._last_request_count += 1
            if page.status_code != 200:
                raise BigQueryError(f"BIGQUERY_HTTP_{page.status_code}")
            request_count += 1
            page_payload = page.json()
            if not page_payload.get("jobComplete", False):
                raise BigQueryError("BIGQUERY_QUERY_INCOMPLETE")
            pages.extend(page_payload.get("rows", []))
            page_token = page_payload.get("pageToken")
        fields = [field["name"] for field in payload.get("schema", {}).get("fields", [])]
        return _QueryResult(
            rows=tuple(dict(zip(fields, (cell.get("v") for cell in row.get("f", []))))
                       for row in pages),
            bytes_processed=int(payload.get("totalBytesProcessed", 0)),
            request_count=request_count,
            cache_hit=bool(payload.get("cacheHit", False)),
        )

    @staticmethod
    def _decode_weekly_row(row):
        try:
            dma_rows = json.loads(row["current_dma_json"] or "[]")
            if dma_rows is None:
                dma_rows = []
            if not isinstance(dma_rows, list):
                raise ValueError("current DMA observations must be a list")
            current_dma_rows = tuple({
                "dma_id": int(item["dma_id"]),
                "dma_name": item.get("dma_name"),
                "score": item.get("score"),
                "rank": item.get("rank"),
                "percent_gain": item.get("percent_gain"),
                "provider_rows": int(item["provider_rows"]),
                "conflicting_duplicate": bool(item["conflicting_duplicate"]),
            } for item in dma_rows)
            return {
                "source_id": row["source_id"],
                "refresh_date": date.fromisoformat(row["refresh_date"]),
                "term": row["term"],
                "week": date.fromisoformat(row["week"]),
                "latest_week": date.fromisoformat(row["latest_week"]),
                "dma_count": int(row["dma_count"]),
                "provider_row_count": int(row["provider_row_count"]),
                "scored_dma_count": int(row["scored_dma_count"]),
                "ranked_dma_count": int(row["ranked_dma_count"]),
                "mean_relative_interest": _optional_float(row["mean_relative_interest"]),
                "min_relative_interest": _optional_float(row["min_relative_interest"]),
                "max_relative_interest": _optional_float(row["max_relative_interest"]),
                "mean_provider_rank": _optional_float(row["mean_provider_rank"]),
                "best_provider_rank": _optional_int(row["best_provider_rank"]),
                "worst_provider_rank": _optional_int(row["worst_provider_rank"]),
                "percent_gain_dma_count": int(row["percent_gain_dma_count"]),
                "min_provider_percent_gain": _optional_int(row["min_provider_percent_gain"]),
                "max_provider_percent_gain": _optional_int(row["max_provider_percent_gain"]),
                "duplicate_rows": int(row["duplicate_rows"]),
                "conflicting_dma_observations": int(row["conflicting_dma_observations"]),
                "current_dma_rows": current_dma_rows,
            }
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise BigQueryError("BIGQUERY_ROW_INVALID") from exc


@dataclass(frozen=True)
class _QueryResult:
    rows: tuple[dict[str, Any], ...]
    bytes_processed: int
    request_count: int
    cache_hit: bool


def _optional_float(value):
    return None if value is None else float(value)


def _optional_int(value):
    return None if value is None else int(value)
