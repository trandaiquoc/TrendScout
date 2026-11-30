"""PostgreSQL collection summary reads; not yet composed into runtime."""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from time import perf_counter

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from app.storage.postgres_connection import PostgresConnectionError, postgres_connection
from app.storage.postgres_migrations import _SCHEMA_NAME

_logger = logging.getLogger(__name__)
_TIMED_READS = frozenset({
    "analytics_overview_inputs", "latest_dataset", "search_keywords", "search_dashboard_keywords",
    "keyword_detail_metadata", "multi_source_trend_profile", "list_collections",
    "dashboard_new_keywords",
})
_SLOW_ANALYTICS_QUERY_MS = 100
_STATEMENT_TIMED_READS = frozenset({
    "analytics_overview_inputs", "list_collections", "search_dashboard_keywords",
    "dashboard_new_keywords",
})


class _TimedAnalyticsConnection:
    """Measure slow persisted-read statements without logging SQL or bound values."""

    def __init__(self, connection, operation_name="read"):
        self._connection = connection
        self._operation_name = operation_name
        self._statement_number = 0

    def execute(self, query, params=(), **kwargs):
        self._statement_number += 1
        started = perf_counter()
        cursor = self._connection.execute(query, params, **kwargs)
        elapsed_ms = round((perf_counter() - started) * 1000)
        if elapsed_ms >= _SLOW_ANALYTICS_QUERY_MS:
            _logger.info(
                "PostgreSQL persisted statement timing operation=%s statement=%d elapsed_ms=%d",
                self._operation_name,
                self._statement_number,
                elapsed_ms,
            )
        return cursor

    def pipeline(self, *args, **kwargs):
        return self._connection.pipeline(*args, **kwargs)


class CollectionReadError(RuntimeError):
    """Collection data could not be read without changing its meaning."""


def _json_result(row):
    return {key: value.astimezone(timezone.utc).isoformat() if isinstance(value, datetime) else value
            for key, value in row.items()}


def _sqlite_json_integer(field):
    # SQLite CAST(... AS INTEGER) accepts a numeric prefix, truncates real
    # values and clamps overflow. Keys are selected only from this allowlist.
    if field not in {"views_ceil", "provider_rank"}:
        raise ValueError("unsupported evidence sort field")
    value = f"k.evidence->'{field}'"
    text = f"k.evidence->>'{field}'"
    numeric = (f"CASE WHEN jsonb_typeof({value})='number' THEN trunc(({text})::numeric) "
               f"WHEN jsonb_typeof({value})='string' THEN "
               f"COALESCE(substring({text} from '^[[:space:]]*[+-]?[0-9]+')::numeric,0) "
               f"WHEN jsonb_typeof({value})='boolean' THEN CASE WHEN {text}='true' THEN 1 ELSE 0 END "
               "ELSE 0 END")
    return (f"CASE WHEN {value} IS NULL OR jsonb_typeof({value})='null' THEN NULL ELSE "
            f"greatest(-9223372036854775808::numeric,least(9223372036854775807::numeric,({numeric})))::bigint END")


class PostgresCollectionReader:
    def __init__(self, environment, *, schema="trendscout", data_mode_scope=None):
        if not isinstance(schema, str) or not _SCHEMA_NAME.fullmatch(schema):
            raise ValueError("invalid PostgreSQL schema name")
        if data_mode_scope not in (None, "LIVE", "SYNTHETIC"):
            raise ValueError("unsupported Collections data mode scope")
        self._environment, self._schema = dict(environment), schema
        self.data_mode_scope = data_mode_scope

    @property
    def schema(self):
        return self._schema

    def _table(self, name):
        return sql.SQL("{}.{}").format(sql.Identifier(self._schema), sql.Identifier(name))

    def _algorithm_result_freshness_sql(self, alias):
        """Hide completed source scores whose persisted evidence has expired or been removed."""
        if alias not in {"r", "ar"}:
            raise ValueError("unsupported algorithm result alias")
        payload = (
            f"CASE WHEN pg_input_is_valid({alias}.result_json, 'jsonb') "
            f"THEN {alias}.result_json::jsonb ELSE '{{}}'::jsonb END"
        )
        refs = (
            f"CASE WHEN jsonb_typeof(({payload})->'evidence_references')='array' "
            f"THEN ({payload})->'evidence_references' ELSE '[]'::jsonb END"
        )
        active_window = """se.expires_at > statement_timestamp()
            AND se.collected_at >= (
                date_trunc('day', statement_timestamp() AT TIME ZONE 'Asia/Ho_Chi_Minh')
                - interval '6 days'
            ) AT TIME ZONE 'Asia/Ho_Chi_Minh'"""
        return f"""(
            {alias}.status <> 'COMPLETED'
            OR ({payload})->>'source_id' IS NULL
            OR (
                jsonb_array_length({refs}) > 0
                AND NOT EXISTS (
                    SELECT 1 FROM jsonb_array_elements({refs}) AS input_ref(item)
                    WHERE (
                        COALESCE(input_ref.item->>'source_evidence_id',
                                 input_ref.item->>'evidence_id') IS NOT NULL
                        AND NOT EXISTS (
                            SELECT 1 FROM {self._schema}.source_evidence se
                            JOIN {self._schema}.evidence_keywords ek ON ek.evidence_id=se.id
                            WHERE se.id=COALESCE(input_ref.item->>'source_evidence_id',
                                                 input_ref.item->>'evidence_id')
                              AND ek.keyword_id={alias}.keyword_id
                              AND (input_ref.item->>'source_id' IS NULL
                                   OR se.source_id=input_ref.item->>'source_id')
                              AND {active_window}
                        )
                    ) OR (
                        input_ref.item->>'observation_date' IS NOT NULL
                        AND input_ref.item->>'input_digest' IS NOT NULL
                        AND (
                            NOT EXISTS (
                                SELECT 1 FROM {self._schema}.algorithm_observations o
                                WHERE o.keyword_id={alias}.keyword_id
                                  AND o.source=input_ref.item->>'source_id'
                                  AND o.observation_date::text=input_ref.item->>'observation_date'
                                  AND o.metric=input_ref.item->>'metric'
                                  AND o.unit=input_ref.item->>'unit'
                                  AND o.input_digest=input_ref.item->>'input_digest'
                                  AND (input_ref.item->>'status' IS NULL
                                       OR o.status=input_ref.item->>'status')
                            )
                            OR EXISTS (
                            SELECT 1 FROM {self._schema}.algorithm_observations o
                            WHERE o.keyword_id={alias}.keyword_id
                              AND o.source=input_ref.item->>'source_id'
                              AND o.observation_date::text=input_ref.item->>'observation_date'
                              AND o.metric=input_ref.item->>'metric'
                              AND o.unit=input_ref.item->>'unit'
                              AND o.input_digest=input_ref.item->>'input_digest'
                              AND (input_ref.item->>'status' IS NULL
                                   OR o.status=input_ref.item->>'status')
                              AND NOT (
                                  (o.status='OBSERVED' AND EXISTS (
                                      SELECT 1 FROM {self._schema}.evidence_keywords ek
                                      JOIN {self._schema}.source_evidence se ON se.id=ek.evidence_id
                                      WHERE ek.keyword_id=o.keyword_id
                                        AND se.source_id=o.source
                                        AND COALESCE(se.query_scope->>'observation_date',
                                            (se.observed_at AT TIME ZONE 'UTC')::date::text)
                                            =o.observation_date::text
                                        AND (se.query_scope->>'country_scope' IS NULL
                                             OR se.query_scope->>'country_scope'=o.country)
                                        AND (se.query_scope->>'access' IS NULL
                                             OR se.query_scope->>'access'=o.access)
                                        AND (se.query_scope->>'project' IS NULL
                                             OR se.query_scope->>'project'=o.project)
                                        AND {active_window}
                                  ))
                                  OR (o.status<>'OBSERVED' AND EXISTS (
                                      SELECT 1 FROM {self._schema}.source_evidence se
                                      WHERE se.source_id=o.source
                                        AND COALESCE(se.query_scope->>'observation_date',
                                            (se.observed_at AT TIME ZONE 'UTC')::date::text)
                                            =o.observation_date::text
                                        AND (se.query_scope->>'country_scope' IS NULL
                                             OR se.query_scope->>'country_scope'=o.country)
                                        AND (se.query_scope->>'access' IS NULL
                                             OR se.query_scope->>'access'=o.access)
                                        AND (se.query_scope->>'project' IS NULL
                                             OR se.query_scope->>'project'=o.project)
                                        AND {active_window}
                                  ))
                              )
                            )
                        )
                    )
                )
            )
        )"""

    def _read(self, operation, *, operation_name=None):
        operation_name = operation_name or operation.__qualname__.split(".<locals>", 1)[0].rsplit(".", 1)[-1]
        total_started = perf_counter()
        try:
            with postgres_connection(self._environment) as db:
                connection_ready = perf_counter()
                db.row_factory = dict_row
                with db.transaction():
                    with db.pipeline():
                        db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                        db.execute("SELECT set_config('statement_timeout', '30s', true)")
                    query_started = perf_counter()
                    read_connection = (
                        _TimedAnalyticsConnection(db, operation_name)
                        if operation_name in _STATEMENT_TIMED_READS
                        else db
                    )
                    result = operation(read_connection)
                    query_finished = perf_counter()
                if operation_name in _TIMED_READS:
                    _logger.info(
                        "PostgreSQL persisted read timing operation=%s connection_ms=%d "
                        "query_ms=%d total_ms=%d",
                        operation_name,
                        round((connection_ready - total_started) * 1000),
                        round((query_finished - query_started) * 1000),
                        round((query_finished - total_started) * 1000),
                    )
                return result
        except psycopg.Error as exc:
            state = getattr(exc, "sqlstate", None)
            raise CollectionReadError(f"collection database read failed ({state or 'database'})") from None
        except PostgresConnectionError:
            raise CollectionReadError("collection database read failed (connection)") from None

    def keyword_evidence_rows(self, *, source_id, project_prefix=None, data_mode=None,
                              eligible_only=False, limit=5000):
        """Read bounded source candidates without exposing a database connection."""
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id is required")
        if project_prefix is not None and (not isinstance(project_prefix, str) or not project_prefix):
            raise ValueError("project_prefix must be non-empty when provided")
        if data_mode is not None and (not isinstance(data_mode, str) or not data_mode.strip()):
            raise ValueError("data_mode must be non-empty when provided")
        if self.data_mode_scope and data_mode not in (None, self.data_mode_scope):
            raise ValueError("data_mode conflicts with store scope")
        if type(eligible_only) is not bool:
            raise TypeError("eligible_only must be a boolean")
        if type(limit) is not int or not 1 <= limit <= 5000:
            raise ValueError("limit must be between 1 and 5000")

        conditions = [sql.SQL("source=%s")]
        parameters = [source_id]
        effective_mode = self.data_mode_scope or data_mode
        if effective_mode:
            conditions.append(sql.SQL("data_mode=%s"))
            parameters.append(effective_mode)
        if project_prefix is not None:
            conditions.append(sql.SQL("substring(project from 1 for char_length(%s))=%s"))
            parameters.extend((project_prefix, project_prefix))
        if eligible_only:
            conditions.append(sql.SQL("eligible=1"))
        parameters.append(limit)
        where = sql.SQL(" AND ").join(conditions)

        def read(db):
            rows = db.execute(
                sql.SQL("SELECT id,keyword,normalized,source,project,observed_at,data_mode,evidence,eligible "
                        "FROM {} WHERE {} ORDER BY observed_at DESC,id LIMIT %s")
                .format(self._table("keywords"), where), parameters,
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                item["evidence"] = json.dumps(item["evidence"], ensure_ascii=False, sort_keys=True,
                                              separators=(",", ":"))
                result.append(item)
            return result

        return self._read(read)

    def latest_dataset(self):
        scoped = self.data_mode_scope is not None
        params = (self.data_mode_scope,) if scoped else ()
        keyword_filter = sql.SQL("WHERE k.data_mode=%s") if scoped else sql.SQL("")
        dataset_filter = sql.SQL("WHERE data_mode=%s") if scoped else sql.SQL("")

        def read(db):
            snapshot = db.execute(sql.SQL("SELECT * FROM {} {} ORDER BY created_at DESC LIMIT 1")
                                  .format(self._table("dataset_snapshots"), dataset_filter), params).fetchone()
            counts = db.execute(sql.SQL("""SELECT count(*) AS total,
                count(*) FILTER (WHERE k.eligible=1 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE') AS eligible,
                count(*) FILTER (WHERE (k.eligible=0 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE')
                    OR EXISTS (SELECT 1 FROM {} kd WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED')) AS excluded,
                count(*) FILTER (WHERE k.eligible=1 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE'
                    AND EXISTS (SELECT 1 FROM {} m WHERE m.keyword_id=k.id)) AS assigned,
                count(*) FILTER (WHERE k.eligible=1 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE'
                    AND NOT EXISTS (SELECT 1 FROM {} m WHERE m.keyword_id=k.id)) AS unassigned
                FROM {} k LEFT JOIN {} cr ON cr.keyword_id=k.id {}""").format(
                    self._table("keyword_decisions"), self._table("memberships"), self._table("memberships"),
                    self._table("keywords"), self._table("classification_results"), keyword_filter), params).fetchone()
            if snapshot is None:
                legacy = None if scoped else db.execute(sql.SQL("""SELECT * FROM {} WHERE status IN
                    ('COMPLETED','MODEL_UNAVAILABLE') ORDER BY updated_at DESC LIMIT 1""")
                    .format(self._table("fetch_jobs"))).fetchone()
                if legacy is None and not counts["total"]:
                    return None
                coverage = db.execute(sql.SQL("""SELECT array_agg(DISTINCT k.source ORDER BY k.source) AS sources,
                    array_agg(DISTINCT k.data_mode ORDER BY k.data_mode) AS modes,
                    max(k.evidence->>'fetched_at') AS fetched_at,
                    min(left(k.observed_at,10)) AS observation_start,max(left(k.observed_at,10)) AS observation_end
                    FROM {} k {}""").format(self._table("keywords"), keyword_filter), params).fetchone()
                modes = coverage["modes"] or []
                return {"dataset_id": legacy["fetch_id"] if legacy else "legacy-local-ledger",
                        "status": "LEGACY_CACHED", "processing_status": legacy["status"] if legacy else "UNKNOWN",
                        "data_mode": modes[0] if len(modes) == 1 else "MIXED" if modes else "UNKNOWN",
                        "sources": coverage["sources"] or [],
                        "provider_record_count": legacy["available"] if legacy else None,
                        "received_record_count": None, "retained_keyword_count": counts["total"],
                        "eligible_keyword_count": counts["eligible"], "excluded_keyword_count": counts["excluded"],
                        "assigned_keyword_count": counts["assigned"], "unassigned_keyword_count": counts["unassigned"],
                        "observation_start": coverage["observation_start"], "observation_end": coverage["observation_end"],
                        "fetched_at": coverage["fetched_at"], "quality_flags": ["LEGACY_COVERAGE_UNKNOWN"],
                        "coverage_status": "UNKNOWN"}
            item = _json_result(snapshot)
            manifest, flags = item["source_manifest"], item["quality_flags"]
            if (not isinstance(manifest, list) or not all(isinstance(source, dict) and "source_id" in source
                                                          for source in manifest)
                    or not isinstance(flags, list)):
                raise CollectionReadError("stored dataset manifest is invalid")
            item["sources"] = [source["source_id"] for source in manifest]
            item["snapshot_retained_keyword_count"] = item["retained_keyword_count"]
            item["retained_keyword_count"] = counts["total"]
            item["ledger_coverage_status"] = ("MIXED_OR_UNKNOWN"
                if item["snapshot_retained_keyword_count"] < counts["total"] else "SNAPSHOT_ONLY")
            if item["ledger_coverage_status"] == "MIXED_OR_UNKNOWN":
                item["quality_flags"] = sorted(set(flags + ["PRIOR_LEDGER_COVERAGE_UNKNOWN"]))
            for source_key, target_key in (("eligible", "eligible_keyword_count"),
                                           ("excluded", "excluded_keyword_count"),
                                           ("assigned", "assigned_keyword_count"),
                                           ("unassigned", "unassigned_keyword_count")):
                item[target_key] = counts[source_key]
            item["coverage_status"] = "PARTIAL" if item["status"] == "PARTIAL" else "RECORDED"
            return item
        return self._read(read)

    def dashboard_new_keywords(self, *, window_days=7, limit=5):
        """Return newly catalogued eligible keywords; legacy rows stay untracked."""
        if type(window_days) is not int or not 1 <= window_days <= 30:
            raise ValueError("window_days must be between 1 and 30")
        if type(limit) is not int or not 1 <= limit <= 20:
            raise ValueError("limit must be between 1 and 20")
        parameters = (window_days, self.data_mode_scope) if self.data_mode_scope else (window_days,)

        def read(db):
            saved = self._table("keyword_first_saved")
            keywords = self._table("keywords")
            base = sql.SQL(" FROM {} f JOIN {} k ON k.id=f.keyword_id WHERE "
                "f.first_saved_at >= statement_timestamp() - (%s * interval '1 day') "
                "AND k.eligible=1").format(saved, keywords)
            if self.data_mode_scope:
                base += sql.SQL(" AND k.data_mode=%s")
            rows = db.execute(sql.SQL(
                "SELECT k.id,k.keyword,k.source,f.first_saved_at,count(*) OVER() AS total"
            ) + base
                + sql.SQL(" ORDER BY f.first_saved_at DESC,k.id COLLATE \"C\" LIMIT %s"),
                (*parameters, limit)).fetchall()
            total = rows[0]["total"] if rows else 0
            item_fields = ("id", "keyword", "source", "first_saved_at")
            return {"items": [_json_result({key: row[key] for key in item_fields}) for row in rows],
                    "total": total,
                    "window_days": window_days, "legacy_rows_excluded": True}

        return self._read(read)

    def latest_dataset_reuse_summary(self):
        """Read the compact manifest needed to identify unchanged Fetch input."""
        mode_filter = sql.SQL("WHERE data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (self.data_mode_scope,) if self.data_mode_scope else ()

        def read(db):
            row = db.execute(sql.SQL("""SELECT dataset_id,processing_status,
                source_ingestion_status,materialization_status,algorithm_processing_status,
                ai_classification_status,policy_restricted_keyword_count,source_manifest
                FROM {} {} ORDER BY created_at DESC LIMIT 1""").format(
                    self._table("dataset_snapshots"), mode_filter), params).fetchone()
            if row is None:
                return None
            summary = _json_result(row)
            manifest = summary.get("source_manifest")
            if (not isinstance(manifest, list)
                    or not all(isinstance(source, dict)
                               and isinstance(source.get("source_id"), str)
                               for source in manifest)):
                raise CollectionReadError("stored dataset manifest is invalid")
            return summary

        return self._read(read)

    def unassigned_keyword_count(self):
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (self.data_mode_scope,) if self.data_mode_scope else ()

        def read(db):
            return db.execute(sql.SQL("""SELECT count(*) AS total FROM {} k
                WHERE k.eligible=1 {} AND COALESCE((SELECT classification_status FROM {} cr
                    WHERE cr.keyword_id=k.id),'')<>'INELIGIBLE'
                AND NOT EXISTS(SELECT 1 FROM {} m WHERE m.keyword_id=k.id)""").format(
                    self._table("keywords"), mode_filter, self._table("classification_results"),
                    self._table("memberships")), params).fetchone()["total"]

        return self._read(read)

    def count_ai_assigned_keywords(self):
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        parameters = (self.data_mode_scope,) if self.data_mode_scope else ()

        def read(db):
            return db.execute(sql.SQL("SELECT count(DISTINCT m.keyword_id) AS total FROM {} m "
                "JOIN {} k ON k.id=m.keyword_id WHERE m.origin='LOCAL_AI' {}")
                .format(self._table("memberships"), self._table("keywords"), mode_filter),
                parameters).fetchone()["total"]

        return self._read(read)

    def collection_name_candidates(self, name_fingerprint):
        def read(db):
            suppressed = db.execute(sql.SQL("SELECT 1 FROM {} WHERE fingerprint=%s")
                                    .format(self._table("suppression")),
                                    (name_fingerprint,)).fetchone() is not None
            pending_scope = (sql.SQL("AND EXISTS (SELECT 1 FROM jsonb_array_elements_text(p.support_ids) s(value) "
                                     "JOIN {} k ON k.id=s.value WHERE k.data_mode=%s)").format(
                                         self._table("keywords")) if self.data_mode_scope else sql.SQL(""))
            parameters = (self.data_mode_scope,) if self.data_mode_scope else ()
            labels = [row["name"] for row in db.execute(sql.SQL(
                "SELECT p.name FROM {} p WHERE p.status='PENDING' ").format(self._table("proposals"))
                + pending_scope, parameters).fetchall()]
            labels.extend(row["label"] for row in db.execute(sql.SQL(
                "SELECT label FROM {} WHERE label<>''").format(self._table("suppression"))).fetchall())
            active = db.execute(sql.SQL("SELECT name,category_id FROM {} WHERE status='ACTIVE'")
                                .format(self._table("collections"))).fetchall()
            from app.collections.identity import fingerprint
            labels.extend(row["name"] for row in active
                          if not row["category_id"] or fingerprint(row["name"]) == name_fingerprint)
            return {"suppressed": suppressed, "labels": labels}

        return self._read(read)

    def load_cached_keywords_for_reclassification(self, identifiers):
        identifiers = list(dict.fromkeys(identifiers))
        if not identifiers:
            return []
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        parameters = (identifiers, self.data_mode_scope) if self.data_mode_scope else (identifiers,)

        def read(db):
            rows = db.execute(sql.SQL("""SELECT k.*,e.entity_id,e.entity_type,e.description AS entity_description,
                e.occupations AS entity_occupations,e.category_ids AS entity_category_ids,
                e.instance_types AS entity_instance_types,e.source_url AS entity_source_url,
                e.method AS entity_context_method,e.status AS entity_context_status,
                e.page_namespace,e.is_disambiguation,e.is_main_page,e.is_main_page_known,
                e.redirected_from,e.page_language FROM {} k LEFT JOIN {} e ON e.keyword_id=k.id
                WHERE k.id=ANY(%s) {}""").format(self._table("keywords"), self._table("entity_context"),
                                                      mode_filter), parameters).fetchall()
            found = {row["id"] for row in rows}
            if found != set(identifiers):
                raise ValueError("CACHED_KEYWORD_NOT_FOUND")
            records = []
            for row in rows:
                item = dict(row)
                for name in ("evidence", "entity_occupations", "entity_category_ids", "entity_instance_types"):
                    value = item.get(name)
                    if isinstance(value, (dict, list)):
                        item[name] = json.dumps(value, ensure_ascii=False, sort_keys=True)
                records.append(item)
            return records

        return self._read(read)

    def resolve_ai_reclassification_scope(self, *, keyword_ids=(), collection_ids=(), include_unassigned=False):
        """Resolve the caller's explicit reclassification selectors to a bounded ID set."""
        keyword_ids = list(dict.fromkeys(keyword_ids))
        collection_ids = list(dict.fromkeys(collection_ids))
        if (type(include_unassigned) is not bool
                or len(keyword_ids) > 200 or len(collection_ids) > 100
                or any(not isinstance(value, str) or not value.strip() or len(value) > 64
                       for value in (*keyword_ids, *collection_ids))
                or not (keyword_ids or collection_ids or include_unassigned)):
            raise ValueError("AI_RECLASSIFICATION_SCOPE_INVALID")

        def read(db):
            if collection_ids:
                active = db.execute(sql.SQL("SELECT id FROM {} WHERE id=ANY(%s) AND status='ACTIVE'")
                                    .format(self._table("collections")), (collection_ids,)).fetchall()
                if {row["id"] for row in active} != set(collection_ids):
                    raise ValueError("AI_COLLECTION_NOT_FOUND")
            clauses = []
            parameters = []
            if keyword_ids:
                clauses.append(sql.SQL("k.id=ANY(%s)"))
                parameters.append(keyword_ids)
            if collection_ids:
                clauses.append(sql.SQL("EXISTS(SELECT 1 FROM {} m WHERE m.keyword_id=k.id "
                    "AND m.collection_id=ANY(%s))").format(self._table("memberships")))
                parameters.append(collection_ids)
            if include_unassigned:
                clauses.append(sql.SQL("k.eligible=1 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE' "
                    "AND NOT EXISTS(SELECT 1 FROM {} m WHERE m.keyword_id=k.id)")
                    .format(self._table("memberships")))
            mode_filter = sql.SQL(" AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
            if self.data_mode_scope:
                parameters.append(self.data_mode_scope)
            rows = db.execute(sql.SQL("SELECT k.id FROM {} k LEFT JOIN {} cr ON cr.keyword_id=k.id ")
                .format(self._table("keywords"), self._table("classification_results"))
                + sql.SQL("WHERE (") + sql.SQL(" OR ").join(clauses) + sql.SQL(")") + mode_filter
                + sql.SQL(" ORDER BY k.id COLLATE \"C\" LIMIT 201"),
                [*parameters]).fetchall()
            if len(rows) > 200:
                raise ValueError("AI_RECLASSIFICATION_SCOPE_TOO_LARGE")
            identifiers = [row["id"] for row in rows]
            if not identifiers:
                raise ValueError("AI_RECLASSIFICATION_SCOPE_EMPTY")
            return identifiers

        return self._read(read)

    def ai_classification_context(self, identifiers, *, allowed_sources, public_collection_ids=()):
        """Load only normalized keyword text, override state, approved evidence IDs, and Collections."""
        identifiers = list(dict.fromkeys(identifiers))
        if not identifiers or len(identifiers) > 200 or any(
                not isinstance(value, str) or not value or len(value) > 64 for value in identifiers):
            raise ValueError("AI_KEYWORD_NOT_FOUND")
        if not isinstance(public_collection_ids, (tuple, list, set, frozenset)):
            raise ValueError("AI_POLICY_DENIED")
        public_collection_ids = list(dict.fromkeys(public_collection_ids))
        if (len(public_collection_ids) > 100
                or any(not isinstance(value, str) or not value or len(value) > 64
                       for value in public_collection_ids)):
            raise ValueError("AI_POLICY_DENIED")
        sources = sorted(set(allowed_sources))
        if any(not isinstance(value, str) or not value or len(value) > 100 for value in sources):
            raise ValueError("AI_POLICY_DENIED")
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        mode_parameters = (self.data_mode_scope,) if self.data_mode_scope else ()

        def read(db):
            rows = db.execute(sql.SQL("""SELECT k.id,k.keyword,k.normalized,k.source,k.project,k.observed_at,
                k.data_mode,k.eligible,COALESCE(kd.decision,'') AS decision,
                COALESCE(cr.classification_status,'') AS classification_status,
                COALESCE(cr.entity_id,'') AS entity_id,
                COALESCE(cr.topic_category_ids,'[]'::jsonb) AS categories,
                COALESCE((SELECT jsonb_agg(DISTINCT ek.evidence_id ORDER BY ek.evidence_id)
                    FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                    WHERE ek.keyword_id=k.id AND se.source_id=ANY(%s)
                      AND se.expires_at>statement_timestamp()
                      AND (se.query_scope->>'data_mode' IS NULL
                           OR se.query_scope->>'data_mode'=k.data_mode)), '[]'::jsonb) AS evidence_ids,
                COALESCE((SELECT jsonb_object_agg(se.id,se.expires_at::text)
                    FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                    WHERE ek.keyword_id=k.id AND se.source_id=ANY(%s)
                      AND se.expires_at>statement_timestamp()
                      AND (se.query_scope->>'data_mode' IS NULL
                           OR se.query_scope->>'data_mode'=k.data_mode)), '{{}}'::jsonb) AS evidence_expiry,
                COALESCE((SELECT jsonb_agg(jsonb_build_object(
                    'evidence_id',se.id,'source_id',se.source_id,'display_name',se.display_name,
                    'content_digest',se.content_digest,'query_scope',se.query_scope,
                    'geography',se.geography,'observed_at',se.observed_at,
                    'collected_at',se.collected_at,'expires_at',se.expires_at)
                    ORDER BY se.source_id,se.collected_at,se.id)
                    FROM (SELECT se.id,se.source_id,s.display_name,se.content_digest,se.query_scope,
                        se.geography,se.observed_at,se.collected_at,se.expires_at
                        FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                        JOIN {} s ON s.id=se.source_id
                        WHERE ek.keyword_id=k.id AND se.source_id=ANY(%s)
                          AND se.expires_at>statement_timestamp()
                          AND (se.query_scope->>'data_mode' IS NULL
                               OR se.query_scope->>'data_mode'=k.data_mode)
                        ORDER BY se.collected_at DESC,se.id LIMIT 20) se), '[]'::jsonb) AS evidence_context,
                EXISTS(SELECT 1 FROM {} m WHERE m.keyword_id=k.id AND m.origin='USER') AS user_assigned,
                EXISTS(SELECT 1 FROM {} m WHERE m.keyword_id=k.id AND m.pinned=1) AS user_pinned,
                COALESCE((SELECT jsonb_agg(jsonb_build_object('collection_id',m.collection_id,
                    'origin',m.origin,'pinned',m.pinned,
                    'score',CASE WHEN m.origin='LOCAL_AI' THEN m.score ELSE NULL END,
                    'reason',CASE WHEN m.origin='LOCAL_AI' THEN m.reason ELSE NULL END)
                    ORDER BY m.collection_id,m.origin,m.pinned,m.created_at)
                    FROM {} m WHERE m.keyword_id=k.id),
                    '[]'::jsonb) AS current_memberships,
                COALESCE((SELECT jsonb_agg(DISTINCT f.collection_id ORDER BY f.collection_id)
                    FROM {} f WHERE f.keyword_id=k.id AND f.action='REMOVE'), '[]'::jsonb) AS removed_collection_ids,
                COALESCE(kd.updated_at::text,'') AS override_updated_at
                FROM {} k LEFT JOIN {} kd ON kd.keyword_id=k.id
                LEFT JOIN {} cr ON cr.keyword_id=k.id WHERE k.id=ANY(%s) {}""").format(
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("sources"),
                    self._table("memberships"), self._table("memberships"), self._table("memberships"),
                    self._table("feedback"),
                    self._table("keywords"),
                    self._table("keyword_decisions"), self._table("classification_results"),
                    mode_filter), [sources, sources, sources, identifiers, *mode_parameters]).fetchall()
            found = {row["id"] for row in rows}
            if found != set(identifiers):
                raise ValueError("AI_KEYWORD_NOT_FOUND")
            collections = db.execute(sql.SQL("""SELECT id,name,description,version,auto_match
                FROM {} WHERE status='ACTIVE' AND (category_id IS NULL OR id=ANY(%s))
                ORDER BY id COLLATE "C" """).format(self._table("collections")),
                (public_collection_ids,)).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                if not isinstance(item.get("evidence_ids"), list):
                    raise CollectionReadError("stored AI evidence references are invalid")
                result.append(item)
            return {"keywords": result, "collections": [dict(item) for item in collections]}

        return self._read(read)

    def membership_reconciliation_status(self, run_id):
        if not isinstance(run_id, str) or not run_id or len(run_id) > 128:
            return None
        row = self._read(lambda db: db.execute(sql.SQL(
            "SELECT status FROM {} WHERE id=%s").format(
                self._table("membership_reconciliation_runs")), (run_id,)).fetchone())
        return row["status"] if row else None

    def ai_recommendation_context(self, identifiers, *, allowed_sources):
        """Load bounded business context without source payloads or credentials."""
        identifiers = list(dict.fromkeys(identifiers))
        if not identifiers or len(identifiers) > 20 or any(
                not isinstance(value, str) or not value or len(value) > 64 for value in identifiers):
            raise ValueError("AI_KEYWORD_NOT_FOUND")
        sources = sorted(set(allowed_sources))
        if not sources:
            return {"keywords": [], "collections": []}
        if any(not isinstance(value, str) or not value or len(value) > 100 for value in sources):
            raise ValueError("AI_POLICY_DENIED")
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (sources, sources, sources, identifiers, self.data_mode_scope) if self.data_mode_scope else (
            sources, sources, sources, identifiers)

        def read(db):
            rows = db.execute(sql.SQL("""SELECT k.id,k.keyword,k.normalized,k.source,k.project,k.evidence,
                k.observed_at,k.data_mode,k.eligible,COALESCE(kd.decision,'') AS decision,
                COALESCE(cr.classification_status,'') AS classification_status,
                COALESCE(cr.entity_id,'') AS entity_id,
                COALESCE(cr.topic_category_ids,'[]'::jsonb) AS categories,
                COALESCE((SELECT jsonb_agg(DISTINCT ek.evidence_id ORDER BY ek.evidence_id)
                    FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                    WHERE ek.keyword_id=k.id AND se.source_id=ANY(%s)
                      AND se.expires_at>statement_timestamp()
                      AND (se.query_scope->>'data_mode' IS NULL
                           OR se.query_scope->>'data_mode'=k.data_mode)), '[]'::jsonb) AS evidence_ids,
                COALESCE((SELECT jsonb_object_agg(se.id,se.expires_at::text)
                    FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                    WHERE ek.keyword_id=k.id AND se.source_id=ANY(%s)
                      AND se.expires_at>statement_timestamp()
                      AND (se.query_scope->>'data_mode' IS NULL
                           OR se.query_scope->>'data_mode'=k.data_mode)), '{{}}'::jsonb) AS evidence_expiry,
                COALESCE((SELECT jsonb_agg(jsonb_build_object(
                    'evidence_id',e.id,'source_id',e.source_id,'display_name',e.display_name,
                    'geography',e.geography,'observed_at',e.observed_at,
                    'collected_at',e.collected_at,'expires_at',e.expires_at,
                    'content_digest',e.content_digest,'query_scope',e.query_scope)
                    ORDER BY e.collected_at DESC,e.id)
                    FROM (SELECT se.id,se.source_id,s.display_name,se.geography,se.observed_at,
                        se.collected_at,se.expires_at,se.content_digest,se.query_scope
                        FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                        JOIN {} s ON s.id=se.source_id
                        WHERE ek.keyword_id=k.id AND se.source_id=ANY(%s)
                          AND se.expires_at>statement_timestamp()
                          AND (se.query_scope->>'data_mode' IS NULL
                               OR se.query_scope->>'data_mode'=k.data_mode)
                        ORDER BY se.collected_at DESC,se.id LIMIT 20) e), '[]'::jsonb) AS evidence_context,
                COALESCE((SELECT jsonb_agg(jsonb_build_object('algorithm_id',ar.algorithm_id,
                    'version',ar.version,'status',ar.status,'reason_code',ar.reason_code,
                    'value',ar.value,'metric',ar.metric,'unit',ar.unit,
                    'input_digest',ar.input_digest,'result_json',
                    CASE WHEN pg_input_is_valid(ar.result_json,'jsonb')
                         THEN ar.result_json::jsonb ELSE '{{}}'::jsonb END,
                    'updated_at',ar.updated_at) ORDER BY ar.algorithm_id)
                    FROM {} ar WHERE ar.keyword_id=k.id AND {}), '[]'::jsonb) AS algorithm_results,
                COALESCE((SELECT jsonb_agg(jsonb_build_object('id',c.id,'name',c.name)
                    ORDER BY c.name COLLATE "C") FROM {} m JOIN {} c ON c.id=m.collection_id
                    WHERE m.keyword_id=k.id AND c.status='ACTIVE'), '[]'::jsonb) AS collections
                FROM {} k LEFT JOIN {} kd ON kd.keyword_id=k.id
                LEFT JOIN {} cr ON cr.keyword_id=k.id WHERE k.id=ANY(%s) {}""").format(
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("sources"),
                    self._table("algorithm_results"), sql.SQL(
                        self._algorithm_result_freshness_sql("ar")
                    ),
                    self._table("memberships"),
                    self._table("collections"), self._table("keywords"),
                    self._table("keyword_decisions"), self._table("classification_results"),
                    mode_filter), params).fetchall()
            found = {row["id"] for row in rows}
            if found != set(identifiers):
                raise ValueError("AI_KEYWORD_NOT_FOUND")
            return {"keywords": [dict(row) for row in rows], "collections": []}

        return self._read(read)

    def load_keywords_for_fetch(self, source_ids=None):
        mode_filter = sql.SQL("AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
        mode_parameters = (self.data_mode_scope,) if self.data_mode_scope else ()
        source_filter = sql.SQL("AND id=ANY(%s)") if source_ids is not None else sql.SQL("")
        source_parameters = (list(source_ids),) if source_ids is not None else ()
        parameters = (*mode_parameters, *source_parameters)

        def read(db):
            records = db.execute(sql.SQL("SELECT * FROM {} WHERE eligible=1 {} {} "
                "ORDER BY observed_at DESC,translate(keyword,'ABCDEFGHIJKLMNOPQRSTUVWXYZ',"
                "'abcdefghijklmnopqrstuvwxyz')").format(self._table("keywords"), mode_filter, source_filter),
                parameters).fetchall()
            eligible = db.execute(sql.SQL("SELECT count(*) AS total FROM {} WHERE eligible=1 {}")
                                  .format(self._table("keywords"), mode_filter), mode_parameters).fetchone()["total"]
            excluded = db.execute(sql.SQL("SELECT * FROM {} WHERE eligible=0 {} {} "
                "ORDER BY observed_at DESC,translate(keyword,'ABCDEFGHIJKLMNOPQRSTUVWXYZ',"
                "'abcdefghijklmnopqrstuvwxyz')").format(self._table("keywords"), mode_filter, source_filter),
                parameters).fetchall()

            def as_legacy_record(row):
                item = dict(row)
                if not isinstance(item.get("evidence"), dict):
                    raise CollectionReadError("stored keyword evidence is not an object")
                item["evidence"] = json.dumps(item["evidence"], ensure_ascii=False, sort_keys=True)
                return item

            return {"records": [as_legacy_record(row) for row in records],
                    "excluded_records": [as_legacy_record(row) for row in excluded],
                    "eligible": eligible}

        return self._read(read)

    def load_classification_results(self, keyword_ids):
        identifiers = list(dict.fromkeys(keyword_ids))
        if not identifiers:
            return {}

        def read(db):
            rows = db.execute(sql.SQL("""SELECT keyword_id,classification_input_digest,
                entity_type,entity_id,entity_description,topic_category_ids,subcategory_ids,
                classification_status,classification_reason,confidence_level,commercial_relevance,
                classification_method,classification_version,taxonomy_version,rule_evidence,
                source_evidence,review_status,classified_at
                FROM {} WHERE keyword_id=ANY(%s)""").format(
                    self._table("classification_results")), (identifiers,)).fetchall()
            result = {}
            for row in rows:
                item = dict(row)
                result[item["keyword_id"]] = {
                    "input_digest": item["classification_input_digest"],
                    "result": {
                        "keyword_id": item["keyword_id"],
                        "entity_type": item["entity_type"],
                        "entity_id": item["entity_id"],
                        "entity_description": item["entity_description"],
                        "topic_category_ids": item["topic_category_ids"],
                        "subcategory_ids": item["subcategory_ids"],
                        "classification_status": item["classification_status"],
                        "classification_reason": item["classification_reason"],
                        "confidence_level": item["confidence_level"],
                        "commercial_relevance": item["commercial_relevance"],
                        "classification_method": item["classification_method"],
                        "classification_version": item["classification_version"],
                        "taxonomy_version": item["taxonomy_version"],
                        "rule_evidence": item["rule_evidence"],
                        "source_evidence": item["source_evidence"],
                        "review_status": item["review_status"],
                        "classified_at": item["classified_at"],
                    },
                }
            return result

        return self._read(read)

    def load_keywords_for_collection_processing(self, *, include_invalid_google=False):
        conditions, parameters = [], []
        if include_invalid_google:
            conditions.append(sql.SQL("(eligible=1 OR (source='google_web_serp' AND "
                                      "rejection_reason='INVALID_GOOGLE_TRENDS_RECORD'))"))
        if self.data_mode_scope:
            conditions.append(sql.SQL("data_mode=%s"))
            parameters.append(self.data_mode_scope)
        where = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions) if conditions else sql.SQL("")

        def read(db):
            rows = db.execute(sql.SQL("SELECT * FROM {}" ).format(self._table("keywords")) + where
                              + sql.SQL(" ORDER BY observed_at DESC"), parameters).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                evidence = item.get("evidence")
                if not isinstance(evidence, str):
                    item["evidence"] = json.dumps(evidence, ensure_ascii=False, sort_keys=True)
                result.append(item)
            return result
        return self._read(read)

    def user_member_examples(self, collection_ids):
        identifiers = list(dict.fromkeys(collection_ids))
        result = {identifier: [] for identifier in identifiers}
        if not identifiers:
            return result
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        parameters = (identifiers, self.data_mode_scope) if self.data_mode_scope else (identifiers,)

        def read(db):
            rows = db.execute(sql.SQL("""SELECT collection_id,keyword FROM (
                SELECT m.collection_id,k.keyword,row_number() OVER (PARTITION BY m.collection_id
                    ORDER BY m.created_at DESC) AS position FROM {} m JOIN {} k ON k.id=m.keyword_id
                WHERE m.origin='USER' AND m.collection_id=ANY(%s) {}) ranked WHERE position<=100
                ORDER BY collection_id,position""").format(
                    self._table("memberships"), self._table("keywords"), mode_filter), parameters).fetchall()
            for row in rows:
                result[row["collection_id"]].append(row["keyword"])

        self._read(read)
        return result

    def membership_guardrails(self, keyword_ids, category_collection_ids):
        identifiers = list(dict.fromkeys(keyword_ids))
        category_ids = list(dict.fromkeys(category_collection_ids))
        removed_pairs, removed_keyword_ids, pinned_pairs = set(), set(), set()
        active_category_ids = set()
        mode_filter = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")

        def read(db):
            for offset in range(0, len(identifiers), 500):
                batch = identifiers[offset:offset + 500]
                parameters = (batch, self.data_mode_scope) if self.data_mode_scope else (batch,)
                removed = db.execute(sql.SQL("SELECT f.collection_id,f.keyword_id FROM {} f "
                    "JOIN {} k ON k.id=f.keyword_id WHERE f.action='REMOVE' "
                    "AND f.keyword_id=ANY(%s) {}").format(self._table("feedback"),
                        self._table("keywords"), mode_filter), parameters).fetchall()
                removed_pairs.update((row["collection_id"], row["keyword_id"]) for row in removed)
                removed_keyword_ids.update(row["keyword_id"] for row in removed)
                pinned = db.execute(sql.SQL("SELECT m.collection_id,m.keyword_id FROM {} m "
                    "JOIN {} k ON k.id=m.keyword_id WHERE m.pinned=1 AND m.keyword_id=ANY(%s) {}")
                    .format(self._table("memberships"), self._table("keywords"), mode_filter),
                    parameters).fetchall()
                pinned_pairs.update((row["collection_id"], row["keyword_id"]) for row in pinned)
            for offset in range(0, len(category_ids), 500):
                batch = category_ids[offset:offset + 500]
                rows = db.execute(sql.SQL("SELECT id FROM {} WHERE status='ACTIVE' AND auto_match=1 "
                    "AND id=ANY(%s)").format(self._table("collections")), (batch,)).fetchall()
                active_category_ids.update(row["id"] for row in rows)

        self._read(read)
        return {"removed_pairs": removed_pairs, "removed_keyword_ids": removed_keyword_ids,
                "pinned_pairs": pinned_pairs, "active_category_ids": active_category_ids}

    def list_collections(self):
        scoped = self.data_mode_scope is not None
        visible_filter = sql.SQL("""AND (c.created_by<>'AI' OR c.category_id IS NOT NULL OR EXISTS (
            SELECT 1 FROM {} lm JOIN {} lk ON lk.id=lm.keyword_id
            WHERE lm.collection_id=c.id AND lk.data_mode=%s))""").format(
                self._table("memberships"), self._table("keywords")) if scoped else sql.SQL("")
        member_filter = sql.SQL("AND k.data_mode=%s") if scoped else sql.SQL("")
        params = (self.data_mode_scope, self.data_mode_scope, self.data_mode_scope) if scoped else ()

        def read(db):
            query = sql.SQL("""WITH RECURSIVE visible AS (
                SELECT c.* FROM {} c WHERE c.status='ACTIVE' {}
            ), tree(ancestor, descendant) AS (
                SELECT id,id FROM visible UNION
                SELECT tree.ancestor,c.id FROM tree JOIN visible c ON c.parent_id=tree.descendant
            ), direct AS (
                SELECT m.collection_id,count(DISTINCT k.id) AS n FROM {} m JOIN {} k ON k.id=m.keyword_id {}
                GROUP BY m.collection_id
            ), subtree AS (
                SELECT tree.ancestor,count(DISTINCT k.id) AS n FROM tree
                JOIN {} m ON m.collection_id=tree.descendant JOIN {} k ON k.id=m.keyword_id {}
                GROUP BY tree.ancestor
            ) SELECT c.*,COALESCE(direct.n,0) AS direct_membership_count,
                COALESCE(subtree.n,0) AS subtree_unique_keyword_count
              FROM visible c LEFT JOIN direct ON direct.collection_id=c.id
              LEFT JOIN subtree ON subtree.ancestor=c.id ORDER BY c.updated_at DESC""").format(
                  self._table("collections"), visible_filter,
                  self._table("memberships"), self._table("keywords"), member_filter,
                  self._table("memberships"), self._table("keywords"), member_filter)
            items = []
            for row in db.execute(query, params).fetchall():
                item = _json_result(row)
                if not isinstance(item["examples"], list) or not isinstance(item["exclusions"], list):
                    raise CollectionReadError("stored collection metadata is invalid")
                item["auto_match"] = bool(item["auto_match"])
                item["membership_count"] = item["subtree_unique_keyword_count"]
                items.append(item)
            return items
        return self._read(read, operation_name="list_collections")

    def get_setting(self, key, default=None):
        row = self._read(lambda db: db.execute(sql.SQL("SELECT value FROM {} WHERE key=%s")
            .format(self._table("settings")), (key,)).fetchone())
        return row["value"] if row else default

    def algorithm_results_overview(self, *, limit=100, offset=0, source="",
                                   algorithm_id="", status=""):
        base_filters = [
            sql.SQL("COALESCE(cr.classification_status,'')<>'INELIGIBLE'"),
            sql.SQL(self._algorithm_result_freshness_sql("r")),
        ]
        base_parameters = []
        if self.data_mode_scope:
            base_filters.append(sql.SQL("k.data_mode=%s"))
            base_parameters.append(self.data_mode_scope)
        if source:
            base_filters.append(sql.SQL("k.source=%s"))
            base_parameters.append(source)
        summary_filters = list(base_filters)
        summary_parameters = list(base_parameters)
        if algorithm_id:
            summary_filters.append(sql.SQL("r.algorithm_id=%s"))
            summary_parameters.append(algorithm_id)
        item_filters = list(summary_filters)
        item_parameters = list(summary_parameters)
        if status:
            item_filters.append(sql.SQL("r.status=%s"))
            item_parameters.append(status)
        summary_where = sql.SQL(" AND ").join(summary_filters)
        item_where = sql.SQL("k.eligible=1 AND ") + sql.SQL(" AND ").join(item_filters)

        def read(db):
            counts = db.execute(sql.SQL("""SELECT r.algorithm_id,r.version,
                count(*) FILTER (WHERE r.status='COMPLETED') AS completed,
                count(*) FILTER (WHERE r.status='SKIPPED') AS skipped,
                count(*) FILTER (WHERE r.status='INSUFFICIENT_DATA') AS insufficient_data,
                count(*) FILTER (WHERE r.status='FAILED') AS failed,count(*) AS total,
                max(r.updated_at) AS updated_at FROM {} r JOIN {} k ON k.id=r.keyword_id
                LEFT JOIN {} cr ON cr.keyword_id=k.id WHERE {}
                GROUP BY r.algorithm_id,r.version ORDER BY r.algorithm_id""").format(
                    self._table("algorithm_results"), self._table("keywords"),
                    self._table("classification_results"), summary_where),
                summary_parameters).fetchall()
            total = db.execute(sql.SQL("""SELECT count(*) AS total FROM {} r JOIN {} k ON k.id=r.keyword_id
                LEFT JOIN {} cr ON cr.keyword_id=k.id WHERE {}""").format(
                    self._table("algorithm_results"), self._table("keywords"),
                    self._table("classification_results"), item_where),
                item_parameters).fetchone()["total"]
            rows = db.execute(sql.SQL("""SELECT r.keyword_id,k.keyword,r.algorithm_id,r.version,
                r.status,r.reason_code,r.value,r.metric,r.unit,r.input_digest,r.result_json,r.updated_at
                FROM {} r JOIN {} k ON k.id=r.keyword_id LEFT JOIN {} cr ON cr.keyword_id=k.id
                WHERE {} ORDER BY r.updated_at DESC,
                translate(k.keyword,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz') COLLATE "C",
                k.keyword COLLATE "C",r.algorithm_id LIMIT %s OFFSET %s""").format(
                    self._table("algorithm_results"), self._table("keywords"),
                    self._table("classification_results"), item_where),
                (*item_parameters, limit, offset)).fetchall()
            return {"summary": [_json_result(row) for row in counts],
                    "items": [_json_result(row) for row in rows], "total": total,
                    "limit": limit, "offset": offset,
                    "next_offset": offset + limit if offset + limit < total else None}
        return self._read(read)

    def multi_source_trend_profile(self, keyword_id, *, now=None):
        """Project one canonical phrase across active, mode-matched source lineage."""
        if not isinstance(keyword_id, str) or not keyword_id or len(keyword_id) > 128:
            raise ValueError("keyword_id is required")
        observed_now = now or datetime.now(timezone.utc)
        if (not isinstance(observed_now, datetime) or observed_now.tzinfo is None
                or observed_now.utcoffset() is None):
            raise ValueError("aware profile time is required")
        observed_now = observed_now.astimezone(timezone.utc)

        def read(db):
            scope = sql.SQL("AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
            target_parameters = ((keyword_id, self.data_mode_scope)
                                 if self.data_mode_scope else (keyword_id,))
            target = db.execute(sql.SQL("SELECT id,keyword,data_mode FROM {} WHERE id=%s {}")
                                .format(self._table("keywords"), scope),
                                target_parameters).fetchone()
            if target is None:
                return None

            from app.analysis.keyword_identity import canonical_keyword_digest
            from app.discovery.multi_source import build_multi_source_profile

            canonical_identity = canonical_keyword_digest(target["keyword"])
            mode = target["data_mode"]
            related = db.execute(sql.SQL("""SELECT DISTINCT k.id FROM {} k
                WHERE k.data_mode=%s AND EXISTS (
                    SELECT 1 FROM {} ek JOIN {} se ON se.id=ek.evidence_id
                    WHERE ek.keyword_id=k.id AND se.expires_at>%s
                      AND se.query_scope->>'canonical_keyword_identity'=%s)
                ORDER BY k.id""").format(
                    self._table("keywords"), self._table("evidence_keywords"),
                    self._table("source_evidence")),
                (mode, observed_now, canonical_identity)).fetchall()
            identifiers = sorted({target["id"], *(row["id"] for row in related)})
            keyword_rows = db.execute(sql.SQL("""SELECT id,keyword,normalized,source,project,
                observed_at,data_mode,evidence FROM {} WHERE id=ANY(%s) AND data_mode=%s
                ORDER BY source,project,id""").format(self._table("keywords")),
                (identifiers, mode)).fetchall()
            evidence_rows = db.execute(sql.SQL("""SELECT se.id,se.source_id,s.display_name,
                se.external_id,se.content_digest,se.query_scope,se.geography,se.observed_at,
                se.collected_at,se.expires_at,ek.keyword_id FROM {} ek
                JOIN {} se ON se.id=ek.evidence_id JOIN {} s ON s.id=se.source_id
                JOIN {} k ON k.id=ek.keyword_id WHERE ek.keyword_id=ANY(%s)
                  AND k.data_mode=%s AND se.expires_at>%s
                ORDER BY se.collected_at,se.id,ek.keyword_id""").format(
                    self._table("evidence_keywords"), self._table("source_evidence"),
                    self._table("sources"), self._table("keywords")),
                (identifiers, mode, observed_now)).fetchall()
            algorithm_rows = db.execute(sql.SQL("""SELECT r.keyword_id,r.algorithm_id,r.version,
                r.status,r.reason_code,r.value,r.metric,r.unit,r.input_digest,r.result_json,r.updated_at
                FROM {} r JOIN {} k ON k.id=r.keyword_id WHERE r.keyword_id=ANY(%s)
                  AND k.data_mode=%s AND {} ORDER BY r.keyword_id,r.algorithm_id""").format(
                    self._table("algorithm_results"), self._table("keywords"),
                    sql.SQL(self._algorithm_result_freshness_sql("r"))),
                (identifiers, mode)).fetchall()
            return build_multi_source_profile(
                canonical_keyword=target["keyword"],
                canonical_identity=canonical_identity,
                data_mode=mode,
                keyword_rows=[dict(row) for row in keyword_rows],
                evidence_rows=[dict(row) for row in evidence_rows],
                algorithm_results=[dict(row) for row in algorithm_rows],
                now=observed_now,
            )

        return self._read(read)

    def runtime_storage_metrics(self, model_version):
        scope = sql.SQL("AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
        mode_parameters = (self.data_mode_scope,) if self.data_mode_scope else ()

        def read(db):
            cache = db.execute(sql.SQL("""SELECT count(*) AS vectors,coalesce(sum(dimension),0) AS dimensions,
                string_agg(DISTINCT dimension::text, ',') AS vector_dimensions FROM {} WHERE model_version=%s""")
                .format(self._table("cache")), (model_version,)).fetchone()
            keyword_count = db.execute(sql.SQL("SELECT count(*) AS total FROM {} WHERE TRUE {}")
                .format(self._table("keywords"), scope), mode_parameters).fetchone()["total"]
            database_size = db.execute("SELECT pg_database_size(current_database()) AS bytes").fetchone()["bytes"]
            return {"engine": "POSTGRESQL", "integrity": None, "keyword_records": keyword_count,
                    "cache_vectors": cache["vectors"], "cached_dimensions_total": cache["dimensions"],
                    "vector_dimensions": cache["vector_dimensions"], "database_size_bytes": database_size}
        return self._read(read)

    def recent_dataset_snapshots(self, *, limit=100):
        scope = sql.SQL("WHERE data_mode=%s") if self.data_mode_scope else sql.SQL("")
        parameters = (self.data_mode_scope, limit) if self.data_mode_scope else (limit,)

        def read(db):
            rows = db.execute(sql.SQL("""SELECT status,data_mode,source_manifest,fetched_at,
                observation_start,observation_end FROM {} {} ORDER BY created_at DESC LIMIT %s""")
                .format(self._table("dataset_snapshots"), scope), parameters).fetchall()
            result = []
            for row in rows:
                item = _json_result(row)
                if not isinstance(item["source_manifest"], str):
                    item["source_manifest"] = json.dumps(item["source_manifest"], ensure_ascii=False)
                result.append(item)
            return result
        return self._read(read)

    def fetch_processing_snapshot(self, fetch_id):
        scope = sql.SQL(" AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
        parameters = (fetch_id, self.data_mode_scope) if self.data_mode_scope else (fetch_id,)

        def read(db):
            row = db.execute(sql.SQL("""SELECT dataset_id,status,data_mode,source_manifest,
                fetched_at,processing_status,materialization_status,algorithm_processing_status,
                ai_classification_status,policy_restricted_keyword_count FROM {} WHERE dataset_id=%s""").format(
                    self._table("dataset_snapshots")) + scope, parameters).fetchone()
            if row is None:
                return None
            item = _json_result(row)
            manifest = item.get("source_manifest")
            if isinstance(manifest, str):
                try:
                    manifest = json.loads(manifest)
                except (TypeError, ValueError):
                    return None
            return {**item, "source_manifest": manifest} if isinstance(manifest, list) else None

        return self._read(read)

    def analytics_overview_inputs(self, *, include_analysis_details=True):
        if type(include_analysis_details) is not bool:
            raise ValueError("include_analysis_details must be a boolean")
        scope = sql.SQL("AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        keyword_where = sql.SQL("WHERE k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        dataset_where = sql.SQL("WHERE data_mode=%s") if self.data_mode_scope else sql.SQL("")
        successful_scope = sql.SQL("AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
        parameters = (self.data_mode_scope,) if self.data_mode_scope else ()

        def legacy_row(row, json_fields=()):
            if row is None:
                return None
            item = _json_result(row)
            for field in json_fields:
                value = item.get(field)
                if not isinstance(value, str):
                    item[field] = json.dumps(value, ensure_ascii=False)
            return item

        def read(db):
            with db.pipeline() as pipeline:
                totals_cursor = db.execute(sql.SQL("""SELECT count(*) AS keywords,
                    sum(CASE WHEN k.eligible=1 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE'
                        THEN 1 ELSE 0 END) AS eligible,
                    sum(CASE WHEN (k.eligible=0 AND COALESCE(cr.classification_status,'')<>'INELIGIBLE')
                        OR EXISTS(SELECT 1 FROM {} kd WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED')
                        THEN 1 ELSE 0 END) AS excluded FROM {} k
                    LEFT JOIN {} cr ON cr.keyword_id=k.id {}""").format(
                        self._table("keyword_decisions"), self._table("keywords"),
                        self._table("classification_results"), keyword_where), parameters)
                classifications_cursor = db.execute(sql.SQL("""SELECT cr.classification_status,count(*) AS count
                    FROM {} cr JOIN {} k ON k.id=cr.keyword_id WHERE
                    (k.eligible=1 OR cr.classification_status='INELIGIBLE') AND NOT EXISTS(
                        SELECT 1 FROM {} kd WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED') {}
                    GROUP BY cr.classification_status""").format(
                        self._table("classification_results"), self._table("keywords"),
                        self._table("keyword_decisions"), scope), parameters)
                industry_distribution_cursor = db.execute(sql.SQL("""SELECT categories.category_id,
                    count(DISTINCT k.id) AS keywords
                    FROM {} cr JOIN {} k ON k.id=cr.keyword_id
                    CROSS JOIN LATERAL jsonb_array_elements_text(cr.topic_category_ids)
                        AS categories(category_id)
                    WHERE cr.classification_status='CLASSIFIED' AND k.eligible=1
                    AND NOT EXISTS(SELECT 1 FROM {} kd WHERE kd.keyword_id=k.id
                        AND kd.decision='EXCLUDED') {}
                    GROUP BY categories.category_id ORDER BY keywords DESC,categories.category_id""")
                    .format(self._table("classification_results"), self._table("keywords"),
                            self._table("keyword_decisions"), scope), parameters)
                source_rows_cursor = db.execute(sql.SQL("""SELECT source,count(DISTINCT id) AS keywords,
                    min(left(observed_at,10)) AS first_seen,max(left(observed_at,10)) AS last_seen
                    FROM {} k WHERE TRUE {} GROUP BY source ORDER BY keywords DESC,source""")
                    .format(self._table("keywords"), scope), parameters)
                verification_rows_cursor = db.execute(sql.SQL("""SELECT
                    count(*) FILTER (WHERE evidence->>'data_source'='GOOGLE_TRENDS') AS google_trends_candidates,
                count(*) FILTER (WHERE jsonb_typeof(evidence->'serp_verification')='object') AS google_search_candidates,
                count(*) FILTER (WHERE jsonb_typeof(evidence->'bing_verification')='object') AS bing_search_candidates
                    FROM {} k WHERE k.source='google_web_serp' {}""").format(
                        self._table("keywords"), scope), parameters)
                algorithm_rows_cursor = None
                observations_cursor = None
                top_cursor = None
                history_cursor = None
                membership_count_cursor = None
                unassigned_topic_count_cursor = None
                if include_analysis_details:
                    algorithm_rows_cursor = db.execute(sql.SQL("""SELECT r.algorithm_id,r.version,r.status,count(*) AS count
                    FROM {} r JOIN {} k ON k.id=r.keyword_id LEFT JOIN {} cr ON cr.keyword_id=k.id
                    WHERE COALESCE(cr.classification_status,'')<>'INELIGIBLE'
                      AND {} {}
                    GROUP BY r.algorithm_id,r.version,r.status ORDER BY r.algorithm_id,r.status""").format(
                        self._table("algorithm_results"), self._table("keywords"),
                        self._table("classification_results"),
                        sql.SQL(self._algorithm_result_freshness_sql("r")), scope), parameters)
                    observations_cursor = db.execute(sql.SQL("""SELECT o.source,o.observation_date,
                    count(DISTINCT o.keyword_id) AS keywords,
                    count(*) FILTER (WHERE o.status='OBSERVED') AS observed,
                    count(*) FILTER (WHERE o.status<>'OBSERVED') AS unavailable
                    FROM {} o JOIN {} k ON k.id=o.keyword_id WHERE TRUE {}
                    GROUP BY o.source,o.observation_date ORDER BY o.observation_date,o.source""").format(
                        self._table("algorithm_observations"), self._table("keywords"), scope),
                        parameters)
                    top_cursor = db.execute(sql.SQL("""SELECT k.id,k.keyword,k.source,k.project,k.observed_at,
                    r.value,r.metric,r.unit,r.updated_at,r.result_json FROM {} r JOIN {} k ON k.id=r.keyword_id
                    WHERE r.algorithm_id='observed-volume-rank' AND r.status='COMPLETED' AND r.value IS NOT NULL
                    AND k.eligible=1 AND COALESCE((SELECT classification_status FROM {} cr
                        WHERE cr.keyword_id=k.id),'')<>'INELIGIBLE' {}
                    AND {}
                    ORDER BY r.updated_at DESC,
                    translate(k.keyword,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz') COLLATE "C",
                    k.keyword COLLATE "C" LIMIT 1000""").format(
                        self._table("algorithm_results"), self._table("keywords"),
                        self._table("classification_results"), scope,
                        sql.SQL(self._algorithm_result_freshness_sql("r"))), parameters)
                latest_cursor = db.execute(sql.SQL("""SELECT dataset_id,status,data_mode,source_manifest,
                    provider_record_count,received_record_count,retained_keyword_count,rejected_record_count,
                    observation_start,observation_end,fetched_at,created_at,quality_flags,processing_status,
                    eligible_keyword_count,assigned_keyword_count,unassigned_keyword_count FROM {} {}
                    ORDER BY created_at DESC LIMIT 1""").format(self._table("dataset_snapshots"), dataset_where),
                    parameters)
                if include_analysis_details:
                    history_cursor = db.execute(sql.SQL("""SELECT dataset_id,status,data_mode,source_manifest,
                    provider_record_count,received_record_count,retained_keyword_count,rejected_record_count,
                    observation_start,observation_end,fetched_at,quality_flags,processing_status FROM {} {}
                    ORDER BY created_at DESC LIMIT 30""").format(
                        self._table("dataset_snapshots"), dataset_where), parameters)
                successful_cursor = db.execute(sql.SQL("""SELECT dataset_id,status,data_mode,source_manifest,fetched_at,
                    created_at,observation_start,observation_end,quality_flags FROM {}
                    WHERE status IN ('SUCCESS','PARTIAL') {} ORDER BY created_at DESC LIMIT 1""").format(
                        self._table("dataset_snapshots"), successful_scope), parameters)
                if include_analysis_details:
                    membership_count_cursor = db.execute(sql.SQL("""SELECT count(DISTINCT m.keyword_id) FROM {} m
                    JOIN {} k ON k.id=m.keyword_id LEFT JOIN {} cr ON cr.keyword_id=k.id
                    WHERE COALESCE(cr.classification_status,'')<>'INELIGIBLE' {}""").format(
                        self._table("memberships"), self._table("keywords"),
                        self._table("classification_results"), scope), parameters)
                    unassigned_topic_count_cursor = db.execute(sql.SQL("""SELECT count(*) FROM {} k
                    WHERE k.eligible=1 AND COALESCE((SELECT classification_status FROM {} cr
                        WHERE cr.keyword_id=k.id),'')<>'INELIGIBLE' AND NOT EXISTS(
                        SELECT 1 FROM {} m WHERE m.keyword_id=k.id) {}""").format(
                        self._table("keywords"), self._table("classification_results"),
                        self._table("memberships"), scope), parameters)
                pipeline.sync()
                totals = totals_cursor.fetchone()
                classifications = classifications_cursor.fetchall()
                industry_distribution = industry_distribution_cursor.fetchall()
                source_rows = source_rows_cursor.fetchall()
                verification_rows = verification_rows_cursor.fetchone()
                algorithm_rows = algorithm_rows_cursor.fetchall() if algorithm_rows_cursor else []
                observations = observations_cursor.fetchall() if observations_cursor else []
                top = top_cursor.fetchall() if top_cursor else []
                latest = latest_cursor.fetchone()
                history = history_cursor.fetchall() if history_cursor else []
                successful = successful_cursor.fetchone()
                membership_count = membership_count_cursor.fetchone()["count"] if membership_count_cursor else None
                unassigned_topic_count = (unassigned_topic_count_cursor.fetchone()["count"]
                                          if unassigned_topic_count_cursor else None)
                return {
                    "totals": dict(totals),
                    "classifications": [dict(row) for row in classifications],
                    "industry_distribution": [dict(row) for row in industry_distribution],
                    "source_rows": [dict(row) for row in source_rows],
                    "verification_rows": _json_result(verification_rows) if verification_rows else {},
                    "algorithm_rows": [dict(row) for row in algorithm_rows],
                    "observations": [dict(row) for row in observations],
                    "top": [_json_result(row) for row in top],
                    "latest": legacy_row(latest, ("source_manifest", "quality_flags")),
                    "history": [legacy_row(row, ("source_manifest", "quality_flags")) for row in history],
                    "successful": legacy_row(successful, ("source_manifest", "quality_flags")),
                    "membership_count": membership_count,
                    "unassigned_topic_count": unassigned_topic_count,
                }
        return self._read(read)

    def local_run_history_rows(self, *, limit=None, cursor=None, status=None, mode=None, fetch_id=None):
        conditions, parameters = [], []
        if cursor:
            conditions.append(sql.SQL("(COALESCE(j.updated_at,d.fetched_at)<%s OR "
                "(COALESCE(j.updated_at,d.fetched_at)=%s AND j.fetch_id<%s))"))
            parameters.extend((cursor[0], cursor[0], cursor[1]))
        if status:
            conditions.append(sql.SQL("""(CASE WHEN d.status='SUCCESS' THEN 'COMPLETED'
                WHEN d.status IN ('COMPLETED','PARTIAL','FAILED','ABORTED')
                THEN d.status ELSE j.status END)=%s"""))
            parameters.append(status)
        if mode:
            conditions.append(sql.SQL("d.data_mode=%s"))
            parameters.append(mode)
        if fetch_id:
            conditions.append(sql.SQL("j.fetch_id=%s"))
            parameters.append(fetch_id)
        where = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions) if conditions else sql.SQL("")
        limit_clause = sql.SQL(" LIMIT %s") if limit is not None else sql.SQL("")
        if limit is not None:
            parameters.append(limit)

        def read(db):
            rows = db.execute(sql.SQL("""SELECT j.*,d.dataset_id,d.status AS dataset_status,d.data_mode,
                d.source_manifest,d.provider_record_count,d.received_record_count,d.rejected_record_count,
                d.observation_start,d.observation_end,d.fetched_at,d.quality_flags,d.processing_status,
                COALESCE(j.updated_at,d.fetched_at) AS history_sort_at
                FROM {} j LEFT JOIN {} d ON d.dataset_id=j.fetch_id""").format(
                    self._table("fetch_jobs"), self._table("dataset_snapshots")) + where
                + sql.SQL(" ORDER BY history_sort_at DESC,j.fetch_id DESC") + limit_clause,
                parameters).fetchall()
            result = []
            for row in rows:
                item = _json_result(row)
                for field in ("source_manifest", "quality_flags"):
                    value = item.get(field)
                    if value is not None and not isinstance(value, str):
                        item[field] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                result.append(item)
            return result
        return self._read(read)

    def fetch_collection_processing_result(self, fetch_id):
        row = self._read(lambda db: db.execute(sql.SQL("""SELECT j.status,j.error_code
            FROM {} j JOIN {} d ON d.dataset_id=j.fetch_id
            WHERE j.fetch_id=%s AND d.data_mode='LIVE'
            AND j.status IN ('COMPLETED','MODEL_UNAVAILABLE')
            AND d.processing_status IN ('COMPLETED','MODEL_UNAVAILABLE')""").format(
                self._table("fetch_jobs"), self._table("dataset_snapshots")), (fetch_id,)).fetchone())
        return dict(row) if row is not None else None

    def list_research(self, *, q="", status=None, limit=50, offset=0):
        query = " ".join(q.casefold().split())
        conditions, parameters = [], []
        if self.data_mode_scope:
            conditions.append(sql.SQL("(r.keyword_id IS NULL OR k.data_mode=%s)"))
            parameters.append(self.data_mode_scope)
        if status:
            conditions.append(sql.SQL("r.status=%s"))
            parameters.append(status)
        if query:
            conditions.append(sql.SQL("""translate((r.subject || ' ' || r.hypothesis || ' ' ||
                r.product_category || ' ' || r.niche),
                'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz') LIKE %s"""))
            parameters.append("%" + query + "%")
        where = sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions) if conditions else sql.SQL("")

        def read(db):
            total = db.execute(sql.SQL("SELECT count(*) FROM {} r LEFT JOIN {} k ON k.id=r.keyword_id")
                .format(self._table("research_records"), self._table("keywords")) + where,
                parameters).fetchone()["count"]
            rows = db.execute(sql.SQL("""SELECT r.*,k.keyword,k.source,k.project,k.observed_at,k.data_mode
                FROM {} r LEFT JOIN {} k ON k.id=r.keyword_id""").format(
                    self._table("research_records"), self._table("keywords")) + where
                + sql.SQL(" ORDER BY r.updated_at DESC,r.id COLLATE \"C\" LIMIT %s OFFSET %s"),
                (*parameters, limit, offset)).fetchall()
            return {"items": [_json_result(row) for row in rows], "total": total, "limit": limit,
                    "offset": offset,
                    "next_offset": offset + limit if offset + limit < total else None}
        return self._read(read)

    def collection_exists(self, identifier, *, active=True):
        condition = " AND status='ACTIVE'" if active else ""
        row = self._read(lambda db: db.execute(sql.SQL("SELECT 1 FROM {} WHERE id=%s" + condition)
            .format(self._table("collections")), (identifier,)).fetchone())
        return row is not None

    def has_membership(self, collection_id, keyword_id):
        scope = sql.SQL(" AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (collection_id, keyword_id, self.data_mode_scope) if self.data_mode_scope else (
            collection_id, keyword_id)
        row = self._read(lambda db: db.execute(sql.SQL("""SELECT 1 FROM {} m JOIN {} k
            ON k.id=m.keyword_id WHERE m.collection_id=%s AND m.keyword_id=%s""").format(
                self._table("memberships"), self._table("keywords")) + scope, params).fetchone())
        return row is not None

    def collection_keyword_record(self, identifier):
        scope = sql.SQL(" AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (identifier, self.data_mode_scope) if self.data_mode_scope else (identifier,)
        return self._read(lambda db: db.execute(sql.SQL("SELECT * FROM {} WHERE id=%s")
            .format(self._table("keywords")) + scope, params).fetchone())

    def keyword_records_by_ids(self, identifiers):
        values = list(dict.fromkeys(item for item in identifiers if isinstance(item, str)))
        if not values:
            return []
        scope = sql.SQL(" AND data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (values, self.data_mode_scope) if self.data_mode_scope else (values,)
        return self._read(lambda db: db.execute(sql.SQL(
            "SELECT * FROM {} WHERE id=ANY(%s)").format(self._table("keywords"))
            + scope + sql.SQL(" ORDER BY id"), params).fetchall())

    def classification_for(self, identifier):
        scope = sql.SQL(" AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (identifier, self.data_mode_scope) if self.data_mode_scope else (identifier,)
        return self._read(lambda db: db.execute(sql.SQL("""SELECT cr.* FROM {} cr JOIN {} k
            ON k.id=cr.keyword_id WHERE cr.keyword_id=%s""").format(
                self._table("classification_results"), self._table("keywords")) + scope,
            params).fetchone())

    def keyword_detail_metadata(self, identifier):
        scope = sql.SQL(" AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        params = (identifier, self.data_mode_scope) if self.data_mode_scope else (identifier,)

        def read(db):
            keyword = db.execute(sql.SQL("SELECT 1 FROM {} k WHERE k.id=%s").format(
                self._table("keywords")) + scope, params).fetchone()
            if not keyword:
                return None
            decision = db.execute(sql.SQL("SELECT decision,reason,updated_at FROM {} WHERE keyword_id=%s")
                .format(self._table("keyword_decisions")), (identifier,)).fetchone()
            feedback = db.execute(sql.SQL("""SELECT f.collection_id,c.name,f.action,f.created_at
                FROM {} f LEFT JOIN {} c ON c.id=f.collection_id
                WHERE f.keyword_id=%s ORDER BY f.created_at DESC""").format(
                    self._table("feedback"), self._table("collections")), (identifier,)).fetchall()
            return {"decision": decision, "feedback": feedback}
        return self._read(read)

    def collection_job(self, fetch_id):
        params = ((self.data_mode_scope, fetch_id) if self.data_mode_scope else (fetch_id,))
        dataset_join = (sql.SQL("JOIN {} d ON d.dataset_id=f.fetch_id AND d.data_mode=%s ").format(
            self._table("dataset_snapshots")) if self.data_mode_scope else sql.SQL(""))
        def read(db):
            if self.data_mode_scope:
                query = sql.SQL("SELECT f.*,d.algorithm_processing_status,d.ai_classification_status,"
                    "d.policy_restricted_keyword_count "
                    "FROM {} f ").format(self._table("fetch_jobs")) + dataset_join
            else:
                query = sql.SQL("SELECT f.*,d.algorithm_processing_status,d.ai_classification_status,"
                    "d.policy_restricted_keyword_count "
                    "FROM {} f LEFT JOIN {} d ON d.dataset_id=f.fetch_id ").format(
                        self._table("fetch_jobs"), self._table("dataset_snapshots"))
            row = db.execute(query + sql.SQL("WHERE f.fetch_id=%s"), params).fetchone()
            created = db.execute(sql.SQL("""SELECT name FROM {} WHERE created_by='AI'
                AND reason LIKE %s ORDER BY created_at""").format(self._table("collections")),
                (f"%{fetch_id}%",)).fetchall()
            return row, created
        return self._read(read)

    def workbench_summary(self):
        scoped = self.data_mode_scope is not None
        mode_filter = " AND k.data_mode=%s" if scoped else ""
        mode_params = (self.data_mode_scope,) if scoped else ()
        keywords = self._table("keywords").as_string()
        memberships = self._table("memberships").as_string()
        decisions = self._table("keyword_decisions").as_string()
        classifications = self._table("classification_results").as_string()
        collections = self._table("collections").as_string()
        topic = ("COALESCE((SELECT classification_status FROM " + classifications
                 + " cr WHERE cr.keyword_id=k.id),'')<>'INELIGIBLE'")

        def read(db):
            totals = db.execute("""SELECT count(*) AS stored,
                count(*) FILTER (WHERE k.eligible=1 AND """ + topic + ") AS eligible, "
                "count(*) FILTER (WHERE (k.eligible=0 AND " + topic + ") OR EXISTS(SELECT 1 FROM "
                + decisions + " kd WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED')) AS excluded, "
                "count(*) FILTER (WHERE k.eligible=1 AND " + topic + " AND NOT EXISTS(SELECT 1 FROM "
                + memberships + " m WHERE m.keyword_id=k.id)) AS unclassified, "
                "count(*) FILTER (WHERE k.eligible=1 AND " + topic + " AND EXISTS(SELECT 1 FROM "
                + memberships + " m WHERE m.keyword_id=k.id)) AS assigned FROM " + keywords
                + " k WHERE TRUE" + mode_filter, mode_params).fetchone()
            statuses = {row["classification_status"]: row["total"] for row in db.execute(
                "SELECT cr.classification_status,count(DISTINCT cr.keyword_id) AS total FROM "
                + classifications + " cr JOIN " + keywords + " k ON k.id=cr.keyword_id "
                "WHERE (k.eligible=1 OR cr.classification_status='INELIGIBLE') AND NOT EXISTS "
                "(SELECT 1 FROM " + decisions + " kd WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED')"
                + mode_filter + " GROUP BY cr.classification_status", mode_params).fetchall()}
            assignment = {row["origin"]: row["total"] for row in db.execute(
                "SELECT m.origin,count(DISTINCT m.keyword_id) AS total FROM " + memberships
                + " m JOIN " + keywords + " k ON k.id=m.keyword_id WHERE (m.origin='USER' OR "
                + topic + ")" + mode_filter + " GROUP BY m.origin", mode_params).fetchall()}
            mixed = db.execute("SELECT count(*) AS n FROM " + keywords + " k WHERE " + topic
                + " AND k.eligible=1 AND EXISTS(SELECT 1 FROM " + memberships
                + " m WHERE m.keyword_id=k.id AND m.origin='LOCAL_AI') AND EXISTS(SELECT 1 FROM "
                + memberships + " m WHERE m.keyword_id=k.id AND m.origin='USER')" + mode_filter,
                mode_params).fetchone()["n"]
            if scoped:
                ai_created = db.execute("SELECT count(DISTINCT c.id) AS n FROM " + collections
                    + " c LEFT JOIN " + memberships + " m ON m.collection_id=c.id LEFT JOIN "
                    + keywords + " k ON k.id=m.keyword_id AND k.data_mode=%s WHERE c.status='ACTIVE' "
                    "AND c.created_by='AI' AND c.category_id IS NULL AND k.id IS NOT NULL",
                    (self.data_mode_scope,)).fetchone()["n"]
                sources = [row["source"] for row in db.execute("SELECT DISTINCT source COLLATE \"C\" AS source FROM "
                    + keywords + " WHERE data_mode=%s ORDER BY source",
                    (self.data_mode_scope,)).fetchall()]
                latest_job = db.execute("""SELECT f.fetch_id,f.status,f.stage,f.available,f.eligible,f.processed,
                    f.assigned,f.unassigned,f.created_collections,f.suggestions,f.skipped,f.error_code,f.updated_at
                    FROM {} f JOIN {} d ON d.dataset_id=f.fetch_id WHERE d.data_mode=%s
                    ORDER BY f.updated_at DESC LIMIT 1""".format(
                        self._table("fetch_jobs").as_string(),
                        self._table("dataset_snapshots").as_string()),
                    (self.data_mode_scope,)).fetchone()
            else:
                ai_created = db.execute("SELECT count(*) AS n FROM " + collections
                    + " WHERE status='ACTIVE' AND created_by='AI' AND category_id IS NULL").fetchone()["n"]
                sources = [row["source"] for row in db.execute("SELECT DISTINCT source COLLATE \"C\" AS source FROM "
                    + keywords + " ORDER BY source").fetchall()]
                latest_job = db.execute("""SELECT fetch_id,status,stage,available,eligible,processed,assigned,
                    unassigned,created_collections,suggestions,skipped,error_code,updated_at FROM {}
                    ORDER BY updated_at DESC LIMIT 1""".format(self._table("fetch_jobs").as_string())).fetchone()
            return {"stored_keywords": totals["stored"] or 0,
                "eligible_keywords": totals["eligible"] or 0, "excluded_keywords": totals["excluded"] or 0,
                "unclassified_keywords": totals["unclassified"] or 0, "assigned_keywords": totals["assigned"] or 0,
                "classified_keywords": statuses.get("CLASSIFIED", 0),
                "ambiguous_keywords": statuses.get("AMBIGUOUS", 0),
                "unknown_keywords": statuses.get("UNKNOWN", 0),
                "ineligible_topic_keywords": statuses.get("INELIGIBLE", 0),
                "ai_assigned_keywords": assignment.get("LOCAL_AI", 0),
                "manually_managed_keywords": assignment.get("USER", 0),
                "mixed_origin_keywords": mixed, "ai_created_collections": ai_created,
                "sources": sources, "latest_job": _json_result(latest_job) if latest_job else None}
        return self._read(read)

    def social_workspace_bootstrap(self, *, limit=30, offset=0):
        """Read retained YouTube metadata and source-separated LIVE topic counts."""
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ValueError("INVALID_SOCIAL_LIMIT")
        if type(offset) is not int or not 0 <= offset <= 1000000:
            raise ValueError("INVALID_SOCIAL_OFFSET")

        evidence_table = self._table("source_evidence")
        video_id = "se.payload #>> '{youtube_social_observation,video_id}'"
        evidence_where = sql.SQL("""se.source_id='youtube_video_search'
            AND se.query_scope->>'data_mode'='LIVE'
            AND se.expires_at IS NOT NULL AND se.expires_at > statement_timestamp()
            AND se.collected_at >= statement_timestamp() - interval '30 days'
            AND jsonb_typeof(se.payload->'youtube_social_observation')='object'
            AND se.payload #>> '{youtube_social_observation,kind}'='youtube_search_observation'
            AND """) + sql.SQL(video_id) + sql.SQL(" ~ '^[A-Za-z0-9_-]{11}$'") + sql.SQL("""
            AND length(btrim(COALESCE(
                se.payload #>> '{youtube_social_observation,title}', ''))) BETWEEN 1 AND 500""")
        scope_params = ()
        if self.data_mode_scope:
            evidence_where += sql.SQL(" AND se.query_scope->>'data_mode'=%s")
            scope_params = (self.data_mode_scope,)

        def eligible_videos():
            return sql.SQL("""SELECT DISTINCT ON (""") + sql.SQL(video_id) + sql.SQL(""")
                    se.id AS evidence_id,se.observed_at,se.collected_at,se.expires_at,
                    se.payload->'youtube_social_observation' AS observation
                FROM {} se WHERE """).format(evidence_table) + evidence_where + sql.SQL("""
                ORDER BY """) + sql.SQL(video_id) + sql.SQL(" DESC, se.collected_at DESC, se.id DESC")

        allowed_sources = [
            "wikimedia_pageviews_top_per_country", "google_web_serp", "bing_web_serp",
        ]
        topic_scope = sql.SQL(" AND k.data_mode=%s") if self.data_mode_scope else sql.SQL("")
        topic_parameters = ("LIVE", allowed_sources, self.data_mode_scope) if self.data_mode_scope else (
            "LIVE", allowed_sources,
        )

        def read(db):
            count_row = db.execute(sql.SQL("SELECT count(*) AS total FROM ({}) retained")
                .format(eligible_videos()), scope_params).fetchone()
            video_rows = db.execute(sql.SQL("""SELECT retained.* FROM ({}) retained
                ORDER BY retained.collected_at DESC,retained.evidence_id DESC
                LIMIT %s OFFSET %s""").format(eligible_videos()),
                (*scope_params, limit, offset)).fetchall()
            topic_rows = db.execute(sql.SQL("""SELECT categories.category_id,k.source,
                    count(DISTINCT k.id) AS keyword_count
                FROM {} cr JOIN {} k ON k.id=cr.keyword_id
                CROSS JOIN LATERAL jsonb_array_elements_text(
                    CASE WHEN jsonb_typeof(cr.topic_category_ids)='array'
                        THEN cr.topic_category_ids ELSE '[]'::jsonb END
                ) AS categories(category_id)
                WHERE cr.classification_status='CLASSIFIED' AND k.eligible=1
                    AND k.data_mode=%s AND k.source=ANY(%s)
                    AND NOT EXISTS(SELECT 1 FROM {} kd
                        WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED'){}
                GROUP BY categories.category_id,k.source
                ORDER BY categories.category_id,k.source""").format(
                    self._table("classification_results"), self._table("keywords"),
                    self._table("keyword_decisions"), topic_scope), topic_parameters).fetchall()

            videos = []
            for row in video_rows:
                item = dict(row)
                observation = item.pop("observation", None)
                if not isinstance(observation, dict):
                    continue
                identifier = observation.get("video_id")
                title = observation.get("title")
                if (not isinstance(identifier, str)
                        or not re.fullmatch(r"[A-Za-z0-9_-]{11}", identifier)
                        or not isinstance(title, str) or not title.strip()):
                    continue
                channel = observation.get("channel_title")
                videos.append({
                    "evidence_id": item["evidence_id"],
                    "video_id": identifier,
                    "title": title.strip()[:500],
                    "channel_title": channel.strip()[:200]
                        if isinstance(channel, str) else "",
                    "published_at": observation.get("published_at")
                        if isinstance(observation.get("published_at"), str)
                        and len(observation["published_at"]) <= 40 else None,
                    "result_rank": (observation.get("result_rank")
                        if type(observation.get("result_rank")) is int
                        and 1 <= observation["result_rank"] <= 1000 else None),
                    "query": observation.get("query", "")[:180]
                        if isinstance(observation.get("query"), str) else "",
                    "market_filter": observation.get("market_filter", "")[:40]
                        if isinstance(observation.get("market_filter"), str) else "",
                    "language_filter": observation.get("language_filter", "")[:40]
                        if isinstance(observation.get("language_filter"), str) else "",
                    "source_url": f"https://www.youtube.com/watch?v={identifier}",
                    "observed_at": item["observed_at"],
                    "collected_at": item["collected_at"],
                    "expires_at": item["expires_at"],
                })

            from app.taxonomy.registry import resolve

            topic_by_id = {}
            for row in topic_rows:
                try:
                    category = resolve(row["category_id"])
                except (TypeError, ValueError):
                    continue
                if category.id == "unclassified" or category.status != "active":
                    continue
                topic = topic_by_id.setdefault(category.id, {
                    "category_id": category.id,
                    "category_name": category.display_name,
                    "sources": [],
                })
                topic["sources"].append({
                    "source_id": row["source"],
                    "keyword_count": int(row["keyword_count"] or 0),
                })
            topics = sorted(topic_by_id.values(), key=lambda item: item["category_name"].casefold())
            return {
                "videos": videos,
                "video_total": int(count_row["total"] or 0),
                "video_limit": limit,
                "video_offset": offset,
                "video_retention_days": 30,
                "consumer_topics": topics,
            }

        return self._read(read, operation_name="social_workspace_bootstrap")

    def _keyword_search_plan(self, *, query="", state="all", collection_ids=(), source="",
                             sort="recent", classification="all", evidence="all",
                             date_from="", date_to="", keyword_id=None, evidence_source="",
                             topic_category_id="", include_classification_join=True):
        normalized = " ".join(query.casefold().split())
        clauses, parameters = [], []
        if self.data_mode_scope:
            clauses.append("k.data_mode=%s")
            parameters.append(self.data_mode_scope)
        if normalized:
            escaped = normalized.replace("!", "!!").replace("%", "!%").replace("_", "!_")
            # SQLite LIKE folds ASCII case only; PostgreSQL LIKE is otherwise
            # case-sensitive. Keep the existing behavior for stored legacy text.
            clauses.append("translate(k.normalized,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz') "
                           "LIKE %s ESCAPE '!'")
            parameters.append(f"%{escaped}%")
        if source:
            clauses.append("k.source=%s")
            parameters.append(source)
        if evidence_source == "wikimedia_pageviews_top_per_country":
            clauses.append("k.source='wikimedia_pageviews_top_per_country'")
        elif evidence_source == "google_trends":
            clauses.append("k.source='google_web_serp' AND k.evidence->>'data_source'='GOOGLE_TRENDS'")
        elif evidence_source == "google_web_serp":
            clauses.append("k.source='google_web_serp' AND jsonb_typeof(k.evidence->'serp_verification')='object'")
        elif evidence_source == "bing_web_serp":
            clauses.append("k.source='google_web_serp' AND jsonb_typeof(k.evidence->'bing_verification')='object'")
        elif evidence_source == "youtube_video_search":
            clauses.append("FALSE")
        elif evidence_source:
            raise ValueError("INVALID_EVIDENCE_SOURCE")
        if keyword_id:
            clauses.append("k.id=%s")
            parameters.append(keyword_id)
        memberships = self._table("memberships").as_string()
        decisions = self._table("keyword_decisions").as_string()
        algorithms = self._table("algorithm_results").as_string()
        collections = self._table("collections").as_string()
        topic = "COALESCE(cr.classification_status,'')<>'INELIGIBLE'"
        filters = {
            "excluded": ("k.eligible=0 AND (" + topic + " OR EXISTS(SELECT 1 FROM " + decisions
                         + " kd WHERE kd.keyword_id=k.id AND kd.decision='EXCLUDED'))"),
            "non_topic": "cr.classification_status='INELIGIBLE'",
            "unassigned": ("k.eligible=1 AND " + topic + " AND NOT EXISTS(SELECT 1 FROM "
                           + memberships + " m WHERE m.keyword_id=k.id)"),
            "ai": ("k.eligible=1 AND " + topic + " AND EXISTS(SELECT 1 FROM " + memberships
                   + " m WHERE m.keyword_id=k.id AND m.origin='LOCAL_AI')"),
            "manual": ("EXISTS(SELECT 1 FROM " + memberships + " m WHERE m.keyword_id=k.id AND m.origin='USER')"),
            "mixed": (topic + " AND EXISTS(SELECT 1 FROM " + memberships
                      + " m WHERE m.keyword_id=k.id AND m.origin='LOCAL_AI') AND EXISTS(SELECT 1 FROM "
                      + memberships + " m WHERE m.keyword_id=k.id AND m.origin='USER')"),
            "needs_review": ("k.eligible=1 AND " + topic + " AND (NOT EXISTS(SELECT 1 FROM " + memberships
                             + " m WHERE m.keyword_id=k.id) OR EXISTS(SELECT 1 FROM " + memberships
                             + " m WHERE m.keyword_id=k.id AND m.origin='LOCAL_AI'))"),
        }
        if state != "all":
            if state not in filters:
                raise ValueError("INVALID_KEYWORD_STATE")
            clauses.append(filters[state])
        if classification != "all":
            if classification not in {"CLASSIFIED", "AMBIGUOUS", "UNKNOWN", "INELIGIBLE"}:
                raise ValueError("INVALID_CLASSIFICATION_FILTER")
            clauses.append("cr.classification_status=%s")
            parameters.append(classification)
        if topic_category_id:
            clauses.append("cr.topic_category_ids ? %s")
            parameters.append(topic_category_id)
        metric = "(k.evidence->>'views_ceil' IS NOT NULL OR k.evidence->>'approximate_views' IS NOT NULL)"
        algorithm = ("EXISTS(SELECT 1 FROM " + algorithms
                     + " ar WHERE ar.keyword_id=k.id AND ar.status='COMPLETED' AND "
                     + self._algorithm_result_freshness_sql("ar") + ")")
        if evidence == "metric":
            clauses.append(metric)
        elif evidence == "algorithm":
            clauses.append(algorithm)
        elif evidence == "missing":
            clauses.append("NOT " + metric + " AND NOT " + algorithm)
        elif evidence != "all":
            raise ValueError("INVALID_EVIDENCE_FILTER")
        if date_from:
            clauses.append("left(k.observed_at,10)>=%s")
            parameters.append(date_from)
        if date_to:
            clauses.append("left(k.observed_at,10)<=%s")
            parameters.append(date_to)
        ids = tuple(dict.fromkeys(collection_ids))
        if ids:
            clauses.append("EXISTS(SELECT 1 FROM " + memberships + " m WHERE m.keyword_id=k.id AND m.collection_id IN ("
                "WITH RECURSIVE topic_tree(id) AS (SELECT id FROM " + collections
                + " WHERE id=ANY(%s) UNION SELECT child.id FROM " + collections
                + " child JOIN topic_tree parent ON child.parent_id=parent.id) SELECT id FROM topic_tree))")
            parameters.append(list(ids))
        where = " AND ".join(clauses) or "TRUE"
        ordering = {
            "keyword": 'k.normalized COLLATE "C" ASC,k.id COLLATE "C" ASC',
            "views": _sqlite_json_integer("views_ceil") + ' DESC NULLS LAST,k.id COLLATE "C" ASC',
            "rank": _sqlite_json_integer("provider_rank") + ' ASC NULLS FIRST,k.id COLLATE "C" ASC',
            "recent": 'k.observed_at COLLATE "C" DESC,k.id COLLATE "C" ASC',
        }.get(sort)
        if ordering is None:
            raise ValueError("INVALID_KEYWORD_SORT")
        needs_classification = (
            state != "all" or classification != "all" or bool(topic_category_id)
        )
        classification_join = (
            " LEFT JOIN " + self._table("classification_results").as_string()
            + " cr ON cr.keyword_id=k.id"
            if include_classification_join or needs_classification else ""
        )
        base = " FROM " + self._table("keywords").as_string() + " k" + classification_join + " WHERE " + where
        return base, where, parameters, ordering

    def keyword_ids_query(self, **filters):
        """Return the deterministic ID query and bound parameters for a keyword filter."""
        base, _, parameters, ordering = self._keyword_search_plan(**filters)
        return "SELECT k.id" + base + " ORDER BY " + ordering, parameters

    def search_keywords(self, *, query="", state="all", collection_ids=(), source="",
                        sort="recent", limit=50, offset=0, ids_only=False,
                        classification="all", evidence="all", date_from="", date_to="",
                        keyword_id=None, evidence_source="", topic_category_id="",
                        include_algorithm_results=True):
        base, where, parameters, ordering = self._keyword_search_plan(
            query=query, state=state, collection_ids=collection_ids, source=source, sort=sort,
            classification=classification, evidence=evidence, date_from=date_from,
            date_to=date_to, keyword_id=keyword_id, evidence_source=evidence_source,
            topic_category_id=topic_category_id)
        memberships = self._table("memberships").as_string()
        algorithms = self._table("algorithm_results").as_string()
        collections = self._table("collections").as_string()

        def read(db):
            total = db.execute("SELECT count(*) AS total" + base, parameters).fetchone()["total"]
            if ids_only:
                rows = db.execute("SELECT k.id" + base + " ORDER BY " + ordering, parameters).fetchall()
                return {"ids": [row["id"] for row in rows], "total": total}
            pagination = " LIMIT %s OFFSET %s" if limit is not None else ""
            page_params = [*parameters, limit, offset] if limit is not None else list(parameters)
            query_text = """SELECT k.*,e.entity_id,e.entity_type,e.description AS entity_description,
                e.occupations AS entity_occupations,e.category_ids AS entity_category_ids,
                e.instance_types AS entity_instance_types,cr.entity_type AS classified_entity_type,
                cr.entity_id AS classified_entity_id,cr.entity_description AS classified_entity_description,
                cr.topic_category_ids AS classified_topic_category_ids,cr.subcategory_ids AS classified_subcategory_ids,
                cr.classification_status,cr.confidence_level,cr.commercial_relevance,cr.classification_method,
                cr.classification_version,cr.taxonomy_version,cr.rule_evidence AS classification_rule_evidence,
                cr.source_evidence AS classification_source_evidence,cr.review_status,cr.classified_at,
                cr.classification_reason,e.source_url AS entity_source_url,e.method AS entity_classification_method,
                e.status AS entity_classification_status,e.captured_at AS entity_context_captured_at,
                COALESCE((SELECT jsonb_agg(jsonb_build_object('id',c.id,'name',c.name,'origin',m.origin,
                    'pinned',m.pinned,'score',m.score,'reason',m.reason,'category_id',c.category_id) ORDER BY c.id)
                    FROM """ + memberships + " m JOIN " + collections + """ c ON c.id=m.collection_id
                    WHERE m.keyword_id=k.id),'[]'::jsonb) AS memberships_json FROM """
            query_text += (self._table("keywords").as_string() + " k LEFT JOIN "
                           + self._table("entity_context").as_string() + " e ON e.keyword_id=k.id LEFT JOIN "
                           + self._table("classification_results").as_string()
                           + " cr ON cr.keyword_id=k.id WHERE " + where + " ORDER BY " + ordering + pagination)
            rows = db.execute(query_text, page_params).fetchall()
            by_keyword = {}
            if include_algorithm_results and rows:
                result_rows = db.execute("SELECT keyword_id,algorithm_id,version,status,reason_code,value,metric,unit,"
                    "result_json FROM " + algorithms + " ar WHERE keyword_id=ANY(%s) AND "
                    + self._algorithm_result_freshness_sql("ar")
                    + " ORDER BY keyword_id,algorithm_id",
                    ([row["id"] for row in rows],)).fetchall()
                for result in result_rows:
                    item = dict(result)
                    result_id = item.pop("keyword_id")
                    by_keyword.setdefault(result_id, []).append(item)
            from app.taxonomy.registry import resolve

            items = []
            for row in rows:
                item = _json_result(row)
                item["memberships"] = item.pop("memberships_json")
                for field in ("entity_occupations", "entity_category_ids", "entity_instance_types",
                              "classified_topic_category_ids", "classified_subcategory_ids",
                              "classification_rule_evidence"):
                    if item[field] is None:
                        item[field] = []
                    if not isinstance(item[field], list):
                        raise CollectionReadError("stored keyword metadata is invalid")
                if item["classification_source_evidence"] is None:
                    item["classification_source_evidence"] = {}
                if not isinstance(item["classification_source_evidence"], dict):
                    raise CollectionReadError("stored classification evidence is invalid")
                item["classified_topic_categories"] = [
                    {"id": category_id, "name": resolve(category_id).display_name,
                     "scope": resolve(category_id).scope}
                    for category_id in item["classified_topic_category_ids"]
                ]
                if item.get("classification_status") == "INELIGIBLE":
                    item["eligible"] = 0
                    item["topic_eligible"] = False
                    if not item.get("rejection_reason"):
                        item["rejection_reason"] = "CLASSIFICATION_INELIGIBLE"
                else:
                    item["topic_eligible"] = bool(item.get("eligible"))
                if include_algorithm_results:
                    item["algorithm_results"] = by_keyword.get(item["id"], [])
                items.append(item)
            return {"items": items, "total": total, "limit": limit, "offset": offset,
                    "next_offset": offset + limit if limit is not None and offset + limit < total else None}
        return self._read(read)

    def search_dashboard_keywords(self, *, query="", state="all", collection_ids=(), source="",
                                  sort="recent", limit=50, offset=0,
                                  classification="all", evidence="all", date_from="",
                                  date_to="", evidence_source="", topic_category_id="",
                                  include_total=True):
        """Read only the durable keyword fields rendered by Dashboard lists."""
        base, _, parameters, ordering = self._keyword_search_plan(
            query=query, state=state, collection_ids=collection_ids, source=source,
            sort=sort, classification=classification, evidence=evidence,
            date_from=date_from, date_to=date_to, evidence_source=evidence_source,
            topic_category_id=topic_category_id, include_classification_join=False,
        )

        def read(db):
            count_projection = ",count(*) OVER() AS _match_count" if include_total else ""
            rows = db.execute(
                "SELECT k.id,k.keyword,k.source,k.project,k.observed_at,k.data_mode,"
                "k.eligible,k.evidence" + count_projection + base + " ORDER BY " + ordering
                + (" LIMIT %s OFFSET %s" if limit is not None else ""),
                (*parameters, limit, offset) if limit is not None else parameters,
            ).fetchall()
            total = None
            if include_total:
                total = (rows[0]["_match_count"] if rows else
                         db.execute("SELECT count(*) AS total" + base, parameters).fetchone()["total"])
            items = []
            for row in rows:
                item = _json_result(row)
                item.pop("_match_count", None)
                items.append(item)
            return {
                "items": items,
                "total": total,
                "limit": limit,
                "offset": offset,
                "next_offset": (offset + limit if total is not None and limit is not None
                                and offset + limit < total
                                else None),
            }

        return self._read(read)
