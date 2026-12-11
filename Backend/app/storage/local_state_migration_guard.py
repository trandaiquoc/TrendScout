"""File-only startup guard for state copied by the offline migration command."""

import hashlib
from pathlib import Path

from app.storage.file_atomic_state import FileAtomicStateStore
from app.storage.local_file_security import verify_private_file

MIGRATION_KEY = "local-state-migration-v1"


def legacy_source_is_migrated(source_path: str | Path,
                              destination_directory: str | Path) -> bool:
    """Check file metadata against the migration marker without opening SQLite."""
    source = Path(source_path).expanduser().absolute()
    if not source.exists():
        return True
    verify_private_file(source)
    wal_stat = _sidecar_stat(Path(f"{source}-wal"))
    if wal_stat is not None and wal_stat["size"]:
        return False
    marker = FileAtomicStateStore.for_local_live(destination_directory).read(MIGRATION_KEY)
    source_stat = source.stat()
    return bool(
        marker
        and marker.get("source_file_size") == source_stat.st_size
        and marker.get("source_file_mtime_ns") == source_stat.st_mtime_ns
        and marker.get("source_file_sha256") == _file_sha256(source)
        and marker.get("source_wal") == wal_stat
    )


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
