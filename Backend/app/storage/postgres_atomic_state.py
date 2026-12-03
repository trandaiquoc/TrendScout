"""PostgreSQL implementation of the existing atomic coordination port.

This compatibility boundary preserves the domain callback contract while
persisting changed map entries and source checkpoints separately. It is used
by explicit PostgreSQL compositions; selecting it as the sole runtime
authority still requires legacy coordination migration and writer fencing.
"""

from __future__ import annotations

import json
import re
import time
from copy import deepcopy
from datetime import datetime, timezone

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

from app.ports.atomic_state import CommitOutcomeUnknown
from app.storage.postgres_connection import postgres_connection
from app.storage.postgres_migrations import _SCHEMA_NAME

_KEY = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")
_REFERENCE_DIGEST = re.compile(r"^[a-f0-9]{64}$")
_MAX_BYTES = 8_000_000
_MAX_REFERENCES = 10_000
_SAFE_EXCEPTION_TYPE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,79}$")
_SAFE_SQLSTATE = re.compile(r"^[0-9A-Z]{5}$")


class PostgresCoordinationError(RuntimeError):
    """A coordination transaction could not be completed."""

    def __init__(self, message, *, failure_phase=None, exception_type=None, sqlstate=None,
                 state_size_bytes=None, latency_ms=None):
        super().__init__(message)
        self.failure_phase = failure_phase
        self.exception_type = exception_type
        self.sqlstate = sqlstate
        self.state_size_bytes = state_size_bytes
        self.latency_ms = latency_ms
        self.storage_failure = True


class PostgresCoordinationStateError(ValueError):
    """A coordination payload violates the finite JSON or storage budget contract."""

    def __init__(self, message, *, state_size_bytes=None, storage_failure=False):
        super().__init__(message)
        self.failure_phase = "STATE_VALIDATION"
        self.exception_type = type(self).__name__
        self.sqlstate = None
        self.state_size_bytes = state_size_bytes
        self.latency_ms = None
        self.storage_failure = storage_failure


def _record_failure(error, *, original_error, phase, state_size_bytes, started,
                    storage_failure):
    exception_type = type(original_error).__name__
    nested_exception_type = getattr(original_error, "exception_type", None)
    if (exception_type == "PostgresConnectionError"
            and isinstance(nested_exception_type, str)
            and _SAFE_EXCEPTION_TYPE.fullmatch(nested_exception_type)):
        exception_type = nested_exception_type
    if not _SAFE_EXCEPTION_TYPE.fullmatch(exception_type):
        exception_type = "PostgresError"
    sqlstate = getattr(original_error, "sqlstate", None)
    if not isinstance(sqlstate, str) or not _SAFE_SQLSTATE.fullmatch(sqlstate):
        sqlstate = None
    measured_size = getattr(original_error, "state_size_bytes", state_size_bytes)
    if type(measured_size) is not int or measured_size < 0:
        measured_size = None
    latency_ms = max(0, min(int((time.perf_counter() - started) * 1000), 86_400_000))
    error.failure_phase = phase
    error.exception_type = exception_type
    error.sqlstate = sqlstate
    error.state_size_bytes = measured_size
    error.latency_ms = latency_ms
    error.storage_failure = storage_failure


def _valid_key(key):
    return (isinstance(key, str) and _KEY.fullmatch(key) is not None
            and key not in {".", ".."} and not (key.startswith("__") and key.endswith("__")))


def _validate(value):
    if not isinstance(value, dict):
        raise ValueError("coordination state must be a mapping")

    def keys_are_strings(item):
        if isinstance(item, dict):
            return all(isinstance(key, str) and "\x00" not in key and keys_are_strings(child)
                       for key, child in item.items())
        if isinstance(item, list):
            return all(keys_are_strings(child) for child in item)
        return True

    try:
        if not keys_are_strings(value):
            raise ValueError("invalid JSON object key")
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise PostgresCoordinationStateError(
            "coordination state must be finite UTF-8 JSON",
        ) from None
    if len(encoded) > _MAX_BYTES:
        raise PostgresCoordinationStateError(
            "coordination state exceeds storage budget",
            state_size_bytes=len(encoded), storage_failure=True,
        )
    return len(encoded)


def _flatten(state):
    fields, entries, checkpoints = {}, {}, {}
    for field, value in state.items():
        mapping = isinstance(value, dict)
        fields[field] = (mapping, None if mapping else value)
        if not mapping:
            continue
        for item_key, item in value.items():
            has_checkpoints = (field == "jobs" and isinstance(item, dict)
                               and isinstance(item.get("source_checkpoints"), dict))
            if has_checkpoints:
                item = dict(item)
                for source_id, checkpoint in item.pop("source_checkpoints").items():
                    checkpoints[(item_key, source_id)] = checkpoint
            entries[(field, item_key)] = (item, has_checkpoints)
    return fields, entries, checkpoints


def _same(left, right):
    # Python considers True == 1; the coordination contract must retain JSON
    # types because quota and provider-request validation distinguish them.
    return json.dumps(left, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":")) == json.dumps(
                          right, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":"))


def _timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        return None
    return parsed.astimezone(timezone.utc)


def _payload_references(state):
    references = []

    def visit(value, path=(), job_expiry=None):
        if isinstance(value, dict):
            if len(path) == 2 and path[0] == "jobs":
                job_expiry = _timestamp(value.get("expires_at"))
            for key, child in value.items():
                if (key in {"payload_ref", "snapshot_ref"} and isinstance(child, dict)
                        and isinstance(child.get("digest"), str)
                        and _REFERENCE_DIGEST.fullmatch(child["digest"]) is not None
                        and type(child.get("raw_bytes")) is int
                        and 0 <= child["raw_bytes"] <= 5_700_000
                        and type(child.get("item_count")) is int
                        and 0 <= child["item_count"] <= 5000):
                    expiry = _timestamp(value.get("retain_until"))
                    if job_expiry is not None:
                        expiry = min(expiry, job_expiry) if expiry is not None else job_expiry
                    reference_path = json.dumps(
                        [*path, key], ensure_ascii=False, separators=(",", ":")
                    )
                    references.append((reference_path, child["digest"], expiry))
                    if len(references) > _MAX_REFERENCES:
                        raise ValueError("coordination payload reference limit exceeded")
                visit(child, (*path, key), job_expiry)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, (*path, index), job_expiry)

    visit(state)
    return references


class PostgresAtomicStateStore:
    def __init__(self, environment, *, schema="trendscout"):
        if not isinstance(schema, str) or not _SCHEMA_NAME.fullmatch(schema):
            raise ValueError("invalid PostgreSQL schema name")
        self._environment = dict(environment)
        self._schema = schema

    @property
    def schema(self):
        return self._schema

    def _table(self, name):
        return sql.SQL("{}.{}").format(sql.Identifier(self._schema), sql.Identifier(name))

    def _load(self, connection, keys):
        state = {key: {} for key in keys}
        query = sql.SQL("""SELECT 'FIELD'::text AS row_type,scope,field,
                NULL::text AS item_key,NULL::text AS job_id,NULL::text AS source_id,
                is_mapping,value,NULL::boolean AS has_checkpoints
            FROM {} WHERE scope=ANY(%s)
            UNION ALL
            SELECT 'ENTRY',scope,field,item_key,NULL::text,NULL::text,
                NULL::boolean,value,has_checkpoints
            FROM {} WHERE scope=ANY(%s)
            UNION ALL
            SELECT 'CHECKPOINT',scope,NULL::text,NULL::text,job_id,source_id,
                NULL::boolean,value,NULL::boolean
            FROM {} WHERE scope=ANY(%s)""").format(
                self._table("coordination_fields"),
                self._table("coordination_entries"),
                self._table("coordination_checkpoints"),
            )
        for (row_type, scope, field, item_key, job_id, source_id,
             mapping, value, has_checkpoints) in connection.execute(query, (keys, keys, keys)):
            if row_type == "FIELD":
                state[scope][field] = {} if mapping else value
            elif row_type == "ENTRY":
                if (not isinstance(state[scope].get(field), dict)
                        or has_checkpoints and (field != "jobs" or not isinstance(value, dict))):
                    raise PostgresCoordinationError("stored coordination structure is invalid")
                if has_checkpoints:
                    value["source_checkpoints"] = {}
                state[scope][field][item_key] = value
            else:
                jobs = state[scope].get("jobs")
                job = jobs.get(job_id) if isinstance(jobs, dict) else None
                if not isinstance(job, dict) or not isinstance(job.get("source_checkpoints"), dict):
                    raise PostgresCoordinationError("stored checkpoint structure is invalid")
                job["source_checkpoints"][source_id] = value
        return state

    def _write(self, connection, scope, previous, updated):
        old_fields, old_entries, old_checkpoints = _flatten(previous)
        fields, entries, checkpoints = _flatten(updated)
        with connection.cursor() as cursor:
            for (job_id, source_id) in old_checkpoints.keys() - checkpoints.keys():
                cursor.execute(sql.SQL("DELETE FROM {} WHERE scope=%s AND job_id=%s AND source_id=%s")
                               .format(self._table("coordination_checkpoints")), (scope, job_id, source_id))
            for (field, item_key) in old_entries.keys() - entries.keys():
                cursor.execute(sql.SQL("DELETE FROM {} WHERE scope=%s AND field=%s AND item_key=%s")
                               .format(self._table("coordination_entries")), (scope, field, item_key))
            for field in old_fields.keys() - fields.keys():
                cursor.execute(sql.SQL("DELETE FROM {} WHERE scope=%s AND field=%s")
                               .format(self._table("coordination_fields")), (scope, field))
            for field, (mapping, value) in fields.items():
                if field in old_fields and _same(old_fields[field], (mapping, value)):
                    continue
                cursor.execute(sql.SQL("""INSERT INTO {}(scope,field,is_mapping,value) VALUES (%s,%s,%s,%s)
                    ON CONFLICT(scope,field) DO UPDATE SET is_mapping=EXCLUDED.is_mapping,value=EXCLUDED.value""")
                    .format(self._table("coordination_fields")),
                    (scope, field, mapping, None if mapping else Jsonb(value)))
            for (field, item_key), (value, has_checkpoints) in entries.items():
                if (field, item_key) in old_entries and _same(
                    old_entries[(field, item_key)], (value, has_checkpoints)
                ):
                    continue
                cursor.execute(sql.SQL("""INSERT INTO {}(scope,field,item_key,value,has_checkpoints)
                    VALUES (%s,%s,%s,%s,%s) ON CONFLICT(scope,field,item_key) DO UPDATE
                    SET value=EXCLUDED.value,has_checkpoints=EXCLUDED.has_checkpoints""")
                    .format(self._table("coordination_entries")),
                    (scope, field, item_key, Jsonb(value), has_checkpoints))
            for (job_id, source_id), value in checkpoints.items():
                if ((job_id, source_id) in old_checkpoints
                        and _same(old_checkpoints[(job_id, source_id)], value)):
                    continue
                cursor.execute(sql.SQL("""INSERT INTO {}(scope,job_id,source_id,value) VALUES (%s,%s,%s,%s)
                    ON CONFLICT(scope,job_id,source_id) DO UPDATE SET value=EXCLUDED.value""")
                    .format(self._table("coordination_checkpoints")),
                    (scope, job_id, source_id, Jsonb(value)))
            cursor.execute(sql.SQL("DELETE FROM {} WHERE scope=%s")
                           .format(self._table("source_payload_references")), (scope,))
            references = _payload_references(updated)
            if references:
                # State can retain expired diagnostics after its blob is gone;
                # only index present, still-readable content. The FK serializes
                # a live insert against a concurrent payload deletion. One
                # UNNEST insert keeps large reference sets to one round trip.
                payload = self._table("source_payload_blobs")
                cursor.execute(sql.SQL("""INSERT INTO {}(scope,reference_path,digest,retain_until)
                    SELECT %s,reference.reference_path,payload.digest,
                        LEAST(COALESCE(reference.retain_until,payload.retain_until),
                              payload.retain_until)
                    FROM unnest(%s::text[],%s::text[],%s::timestamptz[])
                        AS reference(reference_path,digest,retain_until)
                    JOIN {} AS payload ON payload.digest=reference.digest::char(64)
                    WHERE LEAST(COALESCE(reference.retain_until,payload.retain_until),
                                payload.retain_until)>clock_timestamp()""").format(
                            self._table("source_payload_references"), payload),
                    (scope, [item[0] for item in references],
                     [item[1] for item in references], [item[2] for item in references]))

    def transact(self, key, operation):
        if not _valid_key(key) or not callable(operation):
            raise ValueError("valid state key and operation required")
        started = time.perf_counter()
        phase = "CONNECT"
        state_size_bytes = None
        wrote = False
        try:
            with postgres_connection(self._environment) as connection:
                with connection.transaction():
                    phase = "TRANSACTION_SETUP"
                    connection.execute("""SELECT set_config('lock_timeout', '10s', true),
                        set_config('statement_timeout', '30s', true),
                        set_config('idle_in_transaction_session_timeout', '30s', true)""")
                    phase = "ADVISORY_LOCK"
                    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                                       ("trendscout-coordination:" + self._schema + ":" + key,))
                    phase = "STATE_LOAD"
                    current = self._load(connection, [key])[key]
                    phase = "STATE_OPERATION"
                    updated, result = operation(deepcopy(current))
                    phase = "STATE_VALIDATION"
                    state_size_bytes = _validate(updated)
                    phase = "STATE_CHANGE_CHECK"
                    changed = not _same(updated, current)
                    if changed:
                        wrote = True
                        phase = "STATE_WRITE"
                        self._write(connection, key, current, updated)
                    phase = "COMMIT"
            return result
        except psycopg.Error as exc:
            if wrote:
                error = CommitOutcomeUnknown("coordination commit outcome unknown")
            else:
                error = PostgresCoordinationError("coordination transaction failed")
            _record_failure(error, original_error=exc, phase=phase,
                            state_size_bytes=state_size_bytes, started=started,
                            storage_failure=True)
            raise error from None
        except Exception as exc:
            _record_failure(
                exc, original_error=exc,
                phase=getattr(exc, "failure_phase", phase),
                state_size_bytes=getattr(exc, "state_size_bytes", state_size_bytes),
                started=started,
                storage_failure=bool(getattr(exc, "storage_failure", False)),
            )
            raise

    def read_many(self, keys):
        if (not isinstance(keys, (tuple, list)) or not keys or len(keys) > 1000
                or any(not _valid_key(key) for key in keys) or len(keys) != len(set(keys))):
            raise ValueError("unique valid state keys required")
        started = time.perf_counter()
        phase = "CONNECT"
        state_size_bytes = None
        try:
            with postgres_connection(self._environment) as connection:
                with connection.transaction():
                    phase = "READ_TRANSACTION_SETUP"
                    connection.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                    connection.execute("SELECT set_config('statement_timeout', '30s', true)")
                    phase = "STATE_READ"
                    result = self._load(connection, list(keys))
                    state_size_bytes = len(json.dumps(
                        result, ensure_ascii=False, allow_nan=False,
                        separators=(",", ":"),
                    ).encode("utf-8"))
                    phase = "READ_COMMIT"
            return result
        except psycopg.Error as exc:
            error = PostgresCoordinationError("coordination read failed")
            _record_failure(error, original_error=exc, phase=phase,
                            state_size_bytes=state_size_bytes, started=started,
                            storage_failure=True)
            raise error from None
        except Exception as exc:
            _record_failure(
                exc, original_error=exc,
                phase=getattr(exc, "failure_phase", phase),
                state_size_bytes=getattr(exc, "state_size_bytes", state_size_bytes),
                started=started,
                storage_failure=bool(getattr(exc, "storage_failure", False)),
            )
            raise
