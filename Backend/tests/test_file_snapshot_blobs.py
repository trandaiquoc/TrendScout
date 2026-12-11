from datetime import datetime, timedelta, timezone

import pytest

from app.storage.file_atomic_state import FileAtomicStateStore
from app.storage.file_snapshot_blobs import FileSnapshotBlobs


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
