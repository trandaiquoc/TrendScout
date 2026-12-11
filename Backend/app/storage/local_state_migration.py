"""Offline, non-destructive import of local SQLite LIVE state into private files.

This module is used by an explicit migration command, never by runtime startup.
The source SQLite file is opened read-only and remains in place after success.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from app.storage.file_atomic_state import FileAtomicStateStore
from app.storage.file_snapshot_blobs import FileSnapshotBlobs
from app.storage.local_file_security import verify_private_file
from app.storage.local_state_migration_guard import MIGRATION_KEY


def migrate_local_sqlite_state(source_path: str | Path,
                               destination_directory: str | Path) -> dict:
    """Copy local admission state and retained blobs without mutating SQLite."""
    source = Path(source_path).expanduser().absolute()
    destination = Path(destination_directory).expanduser().absolute()
    if source == destination or source.parent == destination:
        raise ValueError("source and destination directories must be separate")
    verify_private_file(source)
    source_stat_before = source.stat()
    source_file_digest_before = _file_sha256(source)
    uri = f"{source.as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        connection.execute("PRAGMA query_only=ON")
        connection.execute("BEGIN")
        state_columns = {row[1] for row in connection.execute("PRAGMA table_info(atomic_state)")}
        blob_columns = {row[1] for row in connection.execute("PRAGMA table_info(source_snapshot_blobs)")}
        if not {"state_key", "state_json"} <= state_columns:
            raise ValueError("legacy atomic-state table is unavailable")
        if not {"digest", "payload", "raw_bytes", "item_count", "retain_until"} <= blob_columns:
            raise ValueError("legacy snapshot-blob table is unavailable")
        state_rows = connection.execute(
            "SELECT state_key,state_json FROM atomic_state ORDER BY state_key"
        ).fetchall()
        blob_rows = connection.execute(
            "SELECT digest,payload,raw_bytes,item_count,retain_until "
            "FROM source_snapshot_blobs ORDER BY digest"
        ).fetchall()
        source_stat = source.stat()
        if (source_stat.st_size != source_stat_before.st_size
                or source_stat.st_mtime_ns != source_stat_before.st_mtime_ns
                or _file_sha256(source) != source_file_digest_before):
            raise ValueError("legacy local state changed during the read-only migration")
        wal_path = Path(f"{source}-wal")
        if wal_path.exists() and wal_path.stat().st_size:
            raise ValueError("legacy local state has an active SQLite WAL; stop its writer before migration")
        wal_stat = _sidecar_stat(wal_path)
    finally:
        # Closing the read-only transaction makes no source change.
        connection.close()

    if len(state_rows) > 10_000 or len(blob_rows) > 256:
        raise ValueError("legacy local state exceeds migration bounds")
    parsed_states = []
    for key, serialized in state_rows:
        if not isinstance(key, str) or not isinstance(serialized, str):
            raise ValueError("legacy local state row is invalid")
        try:
            state = json.loads(serialized)
        except json.JSONDecodeError:
            raise ValueError("legacy local state JSON is invalid") from None
        if not isinstance(state, dict):
            raise ValueError("legacy local state must be an object")
        parsed_states.append((key, state, hashlib.sha256(serialized.encode("utf-8")).hexdigest()))

    blob_digests = []
    for digest, payload, raw_bytes, item_count, retain_until in blob_rows:
        if (not isinstance(payload, bytes) or not isinstance(retain_until, str)
                or type(raw_bytes) is not int or type(item_count) is not int):
            raise ValueError("legacy snapshot blob row is invalid")
        blob_digests.append({
            "digest": digest, "payload_sha256": hashlib.sha256(payload).hexdigest(),
            "raw_bytes": raw_bytes, "item_count": item_count,
            "retain_until": retain_until,
        })
    fingerprint_payload = {
        "states": [(key, digest) for key, _state, digest in parsed_states],
        "blobs": blob_digests,
    }
    source_fingerprint = hashlib.sha256(json.dumps(
        fingerprint_payload, ensure_ascii=False, separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")).hexdigest()

    store = FileAtomicStateStore.for_local_live(destination)
    snapshots = FileSnapshotBlobs(store, preserve_expired=True)
    existing_marker = store.read(MIGRATION_KEY)
    if existing_marker:
        same_migration = (
            existing_marker.get("source_fingerprint") == source_fingerprint
            and existing_marker.get("state_count") == len(parsed_states)
            and existing_marker.get("snapshot_count") == len(blob_rows)
        )
        if not same_migration:
            raise ValueError("destination contains a different local-state migration")
        if (existing_marker.get("source_file_size") == source_stat.st_size
                and existing_marker.get("source_file_mtime_ns") == source_stat.st_mtime_ns
                and existing_marker.get("source_file_sha256") == source_file_digest_before
                and existing_marker.get("source_wal") == wal_stat):
            return {"status": "ALREADY_MIGRATED", "state_count": len(parsed_states),
                    "snapshot_count": len(blob_rows)}
        marker = dict(existing_marker)
        marker.update({
            "schema": 2,
            "source_file_size": source_stat.st_size,
            "source_file_mtime_ns": source_stat.st_mtime_ns,
            "source_file_sha256": source_file_digest_before,
            "source_wal": wal_stat,
        })

        def update_marker(current):
            if current != existing_marker:
                raise ValueError("destination migration marker changed during verification")
            return marker, None

        store.transact(MIGRATION_KEY, update_marker)
        if store.read(MIGRATION_KEY) != marker:
            raise ValueError("migration marker readback did not match")
        return {"status": "ALREADY_MIGRATED", "state_count": len(parsed_states),
                "snapshot_count": len(blob_rows)}

    for key, state, _digest in parsed_states:
        def import_state(current, expected=state):
            if current == expected:
                return current, "UNCHANGED"
            if current:
                raise ValueError("destination atomic state conflicts with SQLite")
            return expected, "IMPORTED"

        store.transact(key, import_state)
        if store.read(key) != state:
            raise ValueError("atomic state readback did not match SQLite")

    for digest, payload, raw_bytes, item_count, retain_until in blob_rows:
        snapshots.import_compressed_blob(
            digest=digest, payload=payload, raw_bytes=raw_bytes,
            item_count=item_count, retain_until=datetime.fromisoformat(retain_until),
        )
    marker = {
        "schema": 2,
        "source_fingerprint": source_fingerprint,
        "source_file_size": source_stat.st_size,
        "source_file_mtime_ns": source_stat.st_mtime_ns,
        "source_file_sha256": source_file_digest_before,
        "source_wal": wal_stat,
        "state_count": len(parsed_states),
        "snapshot_count": len(blob_rows),
    }

    def save_marker(current):
        if current and current != marker:
            raise ValueError("destination migration marker conflicts")
        return marker, None

    store.transact(MIGRATION_KEY, save_marker)
    if store.read(MIGRATION_KEY) != marker:
        raise ValueError("migration marker readback did not match")
    return {"status": "MIGRATED", "state_count": len(parsed_states),
            "snapshot_count": len(blob_rows)}


def _sidecar_stat(path: Path):
    if not path.exists():
        return None
    verify_private_file(path)
    metadata = path.stat()
    if metadata.st_size == 0:
        return None
    return {"size": metadata.st_size, "mtime_ns": metadata.st_mtime_ns}


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()
