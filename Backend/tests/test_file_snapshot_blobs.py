from datetime import datetime, timedelta, timezone

import pytest

from app.storage.file_atomic_state import FileAtomicStateStore
from app.storage.file_snapshot_blobs import FileSnapshotBlobs, SnapshotBlobError


def test_file_snapshot_blob_round_trip_and_expiry(tmp_path):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    store = FileAtomicStateStore(tmp_path / "state")
    blobs = FileSnapshotBlobs(store)
    records = [{"keyword": f"term-{index}", "value": index} for index in range(30)]
    reference = blobs.put(records, now=now, retain_until=now + timedelta(hours=1))

    assert blobs.get(reference, now=now) == records
    assert blobs.purge_expired(now=now + timedelta(hours=2)) == 1
    with pytest.raises(ValueError, match="missing or expired"):
        blobs.get(reference, now=now + timedelta(hours=2))


def test_file_snapshot_blob_preserves_referenced_expired_payload(tmp_path):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    store = FileAtomicStateStore(tmp_path / "state")
    blobs = FileSnapshotBlobs(store)
    reference = blobs.put([{"keyword": "sample"}], now=now,
                          retain_until=now + timedelta(seconds=1))
    store.transact("fetch-job", lambda _state: ({"snapshot_ref": reference}, None))

    result = blobs.delete_expired_unreferenced(
        [reference["digest"]], now=now + timedelta(seconds=2),
    )
    assert result == {"deleted": 0, "retained_referenced": 1}
    assert blobs.get(reference, now=now) == [{"keyword": "sample"}]


def test_file_snapshot_blob_detects_corruption(tmp_path):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    blobs = FileSnapshotBlobs(FileAtomicStateStore(tmp_path / "state"))
    reference = blobs.put([{"keyword": "sample"}], now=now,
                          retain_until=now + timedelta(hours=1))
    path = blobs.directory / f"{reference['digest']}.blob"
    path.write_bytes(b"corrupt")

    with pytest.raises(ValueError, match="stored snapshot blob is corrupt"):
        blobs.get(reference, now=now)


def test_file_snapshot_blob_chunks_large_record_lists_with_manifest_readback(tmp_path):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    blobs = FileSnapshotBlobs(FileAtomicStateStore(tmp_path / "state"))
    records = [{"row": index, "payload": "x" * 10_000} for index in range(500)]
    reference = blobs.put(records, now=now, retain_until=now + timedelta(hours=1))

    assert reference["version"] == 1
    assert reference["item_count"] == len(records)
    assert len(reference["chunk_refs"]) > 1
    assert all(chunk["raw_bytes"] <= 3_500_000 for chunk in reference["chunk_refs"])
    assert blobs.get(reference, now=now) == records


def test_file_snapshot_blob_rejects_manifest_tampering(tmp_path):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    blobs = FileSnapshotBlobs(FileAtomicStateStore(tmp_path / "state"))
    records = [{"row": index, "payload": "x" * 10_000} for index in range(500)]
    reference = blobs.put(records, now=now, retain_until=now + timedelta(hours=1))
    reference["chunk_refs"].pop()

    with pytest.raises(ValueError, match="invalid chunked snapshot manifest"):
        blobs.get(reference, now=now)


def test_file_snapshot_blob_reports_exact_single_record_limit_diagnostic(tmp_path):
    now = datetime(2026, 12, 11, tzinfo=timezone.utc)
    blobs = FileSnapshotBlobs(FileAtomicStateStore(tmp_path / "state"))

    with pytest.raises(SnapshotBlobError) as rejected:
        blobs.put([{"payload": "x" * 3_500_010}], now=now,
                  retain_until=now + timedelta(hours=1))

    assert rejected.value.safe_reason_code == "SINGLE_RECORD_BYTE_LIMIT"
    assert rejected.value.size_bytes > rejected.value.limit_bytes == 3_500_000
