"""Private, bounded file blobs for resumable local source checkpoints."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

from app.storage.file_atomic_state import FileAtomicStateStore
from app.storage.local_file_security import (
    UnsafeLocalFile,
    secure_private_directory,
    verify_private_file,
)

_MAX_BLOB_BYTES = 3_500_000
_MAX_COMPRESSED_BYTES = _MAX_BLOB_BYTES + 64 * 1024
_MAX_STORED_BYTES = 128 * 1024 * 1024
_MAX_BLOBS = 256
_INDEX_KEY = "source-snapshot-index"


def _utc(value):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timezone-aware snapshot timestamp required")
    return value.astimezone(timezone.utc)


class FileSnapshotBlobs:
    """Store validated normalized record lists with digest and expiry metadata."""

    def __init__(self, store: FileAtomicStateStore, *, preserve_expired: bool = False):
        if type(store) is not FileAtomicStateStore or type(preserve_expired) is not bool:
            raise ValueError("local file state and explicit expiry policy are required")
        self.store = store
        self.directory = store.directory / "source-snapshots"
        secure_private_directory(self.directory)
        self.preserve_expired = preserve_expired

    def put(self, records, *, now, retain_until):
        now, retain_until = _utc(now), _utc(retain_until)
        if not isinstance(records, list) or len(records) > 5000 or retain_until <= now:
            raise ValueError("bounded records and a future retention deadline are required")
        try:
            raw = json.dumps(records, ensure_ascii=False, allow_nan=False,
                             separators=(",", ":")).encode("utf-8")
        except (TypeError, ValueError, UnicodeError):
            raise ValueError("snapshot records must be finite UTF-8 JSON") from None
        if len(raw) > _MAX_BLOB_BYTES:
            raise ValueError("snapshot record blob exceeds its bounded storage budget")
        digest = hashlib.sha256(raw).hexdigest()
        compressed = zlib.compress(raw, level=3)
        path = self.directory / f"{digest}.blob"
        if path.exists():
            try:
                verify_private_file(path)
                if path.stat().st_size > _MAX_COMPRESSED_BYTES:
                    raise ValueError("stored snapshot blob exceeds its bounded size")
                existing_raw = self._decode(path.read_bytes(), digest, len(raw))
            except (OSError, UnsafeLocalFile, ValueError):
                raise ValueError("existing snapshot blob is corrupt or unsafe") from None
            if existing_raw != raw:
                raise ValueError("snapshot blob digest collision")
        else:
            self._write_blob(path, compressed)

        def reserve(index):
            entries = index.get("blobs", {})
            if not isinstance(entries, dict):
                raise ValueError("snapshot index is invalid")
            entries = dict(entries)
            if not self.preserve_expired:
                entries = {
                    key: value for key, value in entries.items()
                    if isinstance(value, dict)
                    and _parse_expiry(value.get("retain_until")) > now
                }
            existing = entries.get(digest)
            if existing is not None:
                if (existing.get("raw_bytes") != len(raw)
                        or existing.get("item_count") != len(records)
                        or existing.get("stored_bytes") != len(compressed)):
                    raise ValueError("snapshot blob digest collision")
                expiry = max(_parse_expiry(existing["retain_until"]), retain_until)
            else:
                count = len(entries)
                stored_bytes = sum(
                    value.get("stored_bytes", 0) for value in entries.values()
                    if isinstance(value, dict)
                )
                if count >= _MAX_BLOBS or stored_bytes + len(compressed) > _MAX_STORED_BYTES:
                    raise ValueError("snapshot blob staging capacity is full")
                expiry = retain_until
            entries[digest] = {
                "raw_bytes": len(raw), "item_count": len(records),
                "stored_bytes": len(compressed), "retain_until": expiry.isoformat(),
            }
            return {"blobs": entries}, None

        try:
            self.store.transact(_INDEX_KEY, reserve)
        except Exception:
            # An unindexed blob is harmless and will be removed by maintenance.
            raise
        return {"digest": digest, "raw_bytes": len(raw), "item_count": len(records)}

    def import_compressed_blob(self, *, digest, payload, raw_bytes, item_count, retain_until):
        """Import an already-retained legacy blob without extending its expiry."""
        retain_until = _utc(retain_until)
        if (_digest(digest) is None or not isinstance(payload, bytes)
                or len(payload) > _MAX_COMPRESSED_BYTES
                or type(raw_bytes) is not int or not 0 <= raw_bytes <= _MAX_BLOB_BYTES
                or type(item_count) is not int or not 0 <= item_count <= 5000):
            raise ValueError("invalid legacy snapshot blob")
        raw = self._decode(payload, digest, raw_bytes)
        try:
            records = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("legacy snapshot blob JSON is invalid") from None
        if not isinstance(records, list) or len(records) != item_count:
            raise ValueError("legacy snapshot blob count is invalid")
        path = self.directory / f"{digest}.blob"
        if path.exists():
            verify_private_file(path)
            existing = path.read_bytes()
            if self._decode(existing, digest, raw_bytes) != raw:
                raise ValueError("destination snapshot blob conflicts with legacy state")
        else:
            self._write_blob(path, payload)

        metadata = {
            "raw_bytes": raw_bytes, "item_count": item_count,
            "stored_bytes": len(payload), "retain_until": retain_until.isoformat(),
        }

        def reserve(index):
            entries = index.get("blobs", {})
            if not isinstance(entries, dict):
                raise ValueError("snapshot index is invalid")
            entries = dict(entries)
            existing = entries.get(digest)
            if existing is not None and existing != metadata:
                raise ValueError("destination snapshot index conflicts with legacy state")
            if existing is None:
                stored_bytes = sum(
                    value.get("stored_bytes", 0) for value in entries.values()
                    if isinstance(value, dict)
                )
                if len(entries) >= _MAX_BLOBS or stored_bytes + len(payload) > _MAX_STORED_BYTES:
                    raise ValueError("snapshot blob staging capacity is full")
                entries[digest] = metadata
            return {"blobs": entries}, None

        self.store.transact(_INDEX_KEY, reserve)
        return {"digest": digest, "raw_bytes": raw_bytes, "item_count": item_count}

    def get(self, reference, *, now):
        now = _utc(now)
        digest = _digest(reference.get("digest")) if isinstance(reference, dict) else None
        if (digest is None or type(reference.get("raw_bytes")) is not int
                or not 0 <= reference["raw_bytes"] <= _MAX_BLOB_BYTES
                or type(reference.get("item_count")) is not int
                or not 0 <= reference["item_count"] <= 5000):
            raise ValueError("invalid snapshot blob reference")
        entry = self.store.read(_INDEX_KEY).get("blobs", {}).get(digest)
        if not isinstance(entry, dict) or _parse_expiry(entry.get("retain_until")) <= now:
            raise ValueError("snapshot blob is missing or expired")
        if (entry.get("raw_bytes") != reference["raw_bytes"]
                or entry.get("item_count") != reference["item_count"]):
            raise ValueError("snapshot blob reference does not match stored metadata")
        path = self.directory / f"{digest}.blob"
        try:
            verify_private_file(path)
            if path.stat().st_size > _MAX_COMPRESSED_BYTES:
                raise ValueError("stored snapshot blob exceeds its bounded size")
            stored = path.read_bytes()
        except (OSError, UnsafeLocalFile) as exc:
            raise ValueError("snapshot blob is unavailable") from exc
        raw = self._decode(stored, digest, reference["raw_bytes"])
        try:
            records = json.loads(raw.decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ValueError("snapshot blob JSON is invalid") from None
        if not isinstance(records, list) or len(records) != reference["item_count"]:
            raise ValueError("snapshot blob record count is invalid")
        return records

    def purge_expired(self, *, now):
        now = _utc(now)
        removed = []

        def prune(index):
            entries = index.get("blobs", {})
            if not isinstance(entries, dict):
                raise ValueError("snapshot index is invalid")
            kept = {}
            for digest, entry in entries.items():
                if self.preserve_expired or _parse_expiry(entry.get("retain_until")) > now:
                    kept[digest] = entry
                else:
                    removed.append(digest)
            return {"blobs": kept}, None

        self.store.transact(_INDEX_KEY, prune)
        for digest in removed:
            (self.directory / f"{digest}.blob").unlink(missing_ok=True)
        return len(removed)

    def delete_expired_unreferenced(self, digests, *, now):
        now = _utc(now)
        if (not isinstance(digests, (set, frozenset, tuple, list))
                or any(_digest(value) is None for value in digests)):
            raise ValueError("snapshot digest candidates must be lowercase SHA-256 values")
        candidates = set(digests)
        if not candidates:
            return {"deleted": 0, "retained_referenced": 0}
        references = self._referenced_digests()
        retained = candidates & references
        deleted = []

        def prune(index):
            entries = index.get("blobs", {})
            if not isinstance(entries, dict):
                raise ValueError("snapshot index is invalid")
            kept = dict(entries)
            for digest in candidates - retained:
                entry = kept.get(digest)
                if isinstance(entry, dict) and _parse_expiry(entry.get("retain_until")) <= now:
                    del kept[digest]
                    deleted.append(digest)
            return {"blobs": kept}, None

        self.store.transact(_INDEX_KEY, prune)
        for digest in deleted:
            (self.directory / f"{digest}.blob").unlink(missing_ok=True)
        return {"deleted": len(deleted), "retained_referenced": len(retained)}

    def _referenced_digests(self):
        references = set()
        for path in self.store.directory.glob("*.json"):
            try:
                import json
                envelope = json.loads(path.read_text(encoding="utf-8"))
                key = envelope.get("key") if isinstance(envelope, dict) else None
                if not isinstance(key, str):
                    raise ValueError
                state = self.store.read(key)
            except Exception:
                # Invalid operational state blocks garbage collection safely.
                raise ValueError("cannot verify snapshot references") from None
            _collect_references(state, references)
        return references

    def _write_blob(self, destination: Path, content: bytes):
        descriptor, name = tempfile.mkstemp(prefix=".snapshot.", suffix=".tmp", dir=self.directory)
        temp = Path(name)
        try:
            if os.name != "nt":
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb", closefd=True) as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "nt":
                verify_private_file(temp)
            os.replace(temp, destination)
        except Exception:
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass
            raise

    @staticmethod
    def _decode(payload, digest, raw_bytes):
        if not isinstance(payload, bytes) or type(raw_bytes) is not int or not 0 <= raw_bytes <= _MAX_BLOB_BYTES:
            raise ValueError("invalid stored snapshot blob")
        try:
            decompressor = zlib.decompressobj()
            raw = decompressor.decompress(payload, _MAX_BLOB_BYTES + 1)
            if (len(raw) > _MAX_BLOB_BYTES or decompressor.unconsumed_tail
                    or decompressor.unused_data or not decompressor.eof):
                raise ValueError("stored snapshot blob exceeds its bounded size")
            raw += decompressor.flush()
            if len(raw) > _MAX_BLOB_BYTES:
                raise ValueError("stored snapshot blob exceeds its bounded size")
        except zlib.error:
            raise ValueError("stored snapshot blob is corrupt") from None
        if len(raw) != raw_bytes or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("stored snapshot blob integrity check failed")
        return raw


def _digest(value):
    if (not isinstance(value, str) or len(value) != 64
            or any(char not in "0123456789abcdef" for char in value)):
        return None
    return value


def _parse_expiry(value):
    try:
        return _utc(datetime.fromisoformat(value))
    except (TypeError, ValueError):
        raise ValueError("snapshot expiry metadata is invalid") from None


def _collect_references(value, output):
    if isinstance(value, dict):
        reference = value.get("snapshot_ref")
        digest = _digest(reference.get("digest")) if isinstance(reference, dict) else None
        if digest:
            output.add(digest)
        for child in value.values():
            _collect_references(child, output)
    elif isinstance(value, list):
        for child in value:
            _collect_references(child, output)
