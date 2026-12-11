"""Offline migration coverage uses explicitly synthetic SQLite fixture data."""

import hashlib
import json
import os
import sqlite3
import zlib
from pathlib import Path

import pytest

from app.storage.file_atomic_state import FileAtomicStateStore
from app.storage.local_state_migration import migrate_local_sqlite_state
from app.storage.local_state_migration_guard import legacy_source_is_migrated


def _synthetic_source(path: Path):
    payload = json.dumps([{"fixture": "SYNTHETIC"}], separators=(",", ":")).encode()
    compressed = zlib.compress(payload)
    digest = hashlib.sha256(payload).hexdigest()
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE atomic_state (state_key TEXT PRIMARY KEY, state_json TEXT NOT NULL);
        CREATE TABLE source_snapshot_blobs (
            digest TEXT PRIMARY KEY, payload BLOB NOT NULL, raw_bytes INTEGER NOT NULL,
            item_count INTEGER NOT NULL, retain_until TEXT NOT NULL
        );
    """)
    connection.execute("INSERT INTO atomic_state VALUES (?, ?)",
                       ("quota-fixture", '{"mode":"SYNTHETIC"}'))
    connection.execute("INSERT INTO source_snapshot_blobs VALUES (?, ?, ?, ?, ?)",
                       (digest, compressed, len(payload), 1, "2099-01-01T00:00:00+00:00"))
    connection.commit()
    connection.close()
    if os.name != "nt":
        path.chmod(0o600)
    return payload, compressed, digest


def test_migration_copies_state_and_blob_read_only_and_is_idempotent(tmp_path):
    source = tmp_path / "legacy.sqlite"
    destination = tmp_path / "file-state"
    payload, _compressed, digest = _synthetic_source(source)
    before = (source.read_bytes(), source.stat().st_mtime_ns)

    result = migrate_local_sqlite_state(source, destination)
    store = FileAtomicStateStore.for_local_live(destination)
    assert result == {"status": "MIGRATED", "state_count": 1, "snapshot_count": 1}
    assert store.read("quota-fixture") == {"mode": "SYNTHETIC"}
    assert store.read("source-snapshot-index")["blobs"][digest]["item_count"] == 1
    assert (source.read_bytes(), source.stat().st_mtime_ns) == before
    assert legacy_source_is_migrated(source, destination)
    assert migrate_local_sqlite_state(source, destination)["status"] == "ALREADY_MIGRATED"


def test_migration_rejects_active_wal_without_copying(tmp_path):
    source = tmp_path / "legacy.sqlite"
    destination = tmp_path / "file-state"
    _synthetic_source(source)
    wal = Path(f"{source}-wal")
    wal.write_bytes(b"active-wal")
    if os.name != "nt":
        wal.chmod(0o600)
    with pytest.raises(ValueError, match="WAL"):
        migrate_local_sqlite_state(source, destination)


def test_legacy_change_blocks_runtime_migration_gate(tmp_path):
    source = tmp_path / "legacy.sqlite"
    destination = tmp_path / "file-state"
    _synthetic_source(source)
    migrate_local_sqlite_state(source, destination)
    with source.open("ab") as stream:
        stream.write(b" ")
    assert not legacy_source_is_migrated(source, destination)


def test_legacy_same_size_change_with_restored_timestamp_blocks_runtime_gate(tmp_path):
    source = tmp_path / "legacy.sqlite"
    destination = tmp_path / "file-state"
    _synthetic_source(source)
    migrate_local_sqlite_state(source, destination)
    original_stat = source.stat()
    raw = bytearray(source.read_bytes())
    raw[-1] ^= 1
    source.write_bytes(raw)
    os.utime(source, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    assert not legacy_source_is_migrated(source, destination)
