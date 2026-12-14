"""Durable, cross-process atomic state stored as private JSON files.

This adapter is for local operational state such as quota reservations and job
receipts. It uses OS file locks and atomic replacement; it is not a substitute
for the browser workspace's user records or for a multi-host coordination
service.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from app.ports.atomic_state import AtomicStateStore, CommitOutcomeUnknown, State
from app.storage.local_file_security import (
    UnsafeLocalFile,
    secure_private_directory,
    verify_private_file,
)

_KEY = re.compile(r"^[A-Za-z0-9._~-]{1,128}$")
_MAX_STATE_BYTES = 4 * 1024 * 1024
_LOCAL_LIVE_TOKEN = object()
_LOCKS_GUARD = threading.Lock()
_THREAD_LOCKS: dict[str, threading.RLock] = {}


class FileAtomicStateStore:
    """Persist one bounded JSON object per key with an inter-process lock."""

    def __init__(self, directory: str | os.PathLike[str], *,
                 environment_profile: str = "test", data_mode: str = "SYNTHETIC",
                 timeout_seconds: float = 10.0, _local_live_token=None):
        if (type(timeout_seconds) not in {int, float}
                or not 0.1 <= timeout_seconds <= 60
                or environment_profile not in {"local", "test"}
                or data_mode not in {"LIVE", "SYNTHETIC"}
                or (data_mode == "LIVE" and (
                    environment_profile != "local"
                    or _local_live_token is not _LOCAL_LIVE_TOKEN
                    or os.environ.get("VERCEL")
                ))):
            raise ValueError("file state lock timeout must be bounded")
        self.directory = Path(directory).expanduser().absolute()
        secure_private_directory(self.directory)
        self.timeout_seconds = float(timeout_seconds)
        self.data_mode = data_mode

    @classmethod
    def for_local_live(cls, directory, *, timeout_seconds=10.0):
        """Create owner-private local LIVE operational state; no provider call is made."""
        return cls(
            directory, environment_profile="local", data_mode="LIVE",
            timeout_seconds=timeout_seconds, _local_live_token=_LOCAL_LIVE_TOKEN,
        )

    def _paths(self, key: str) -> tuple[Path, Path]:
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise ValueError("valid file-state key required")
        digest = hashlib.sha256(key.encode("ascii")).hexdigest()
        return self.directory / f"{digest}.json", self.directory / f"{digest}.lock"

    def read(self, key: str) -> State:
        return self.transact(key, lambda state: (state, dict(state)))

    def read_many(self, keys):
        if not isinstance(keys, (list, tuple)) or any(
                not isinstance(key, str) or not _KEY.fullmatch(key) for key in keys):
            raise ValueError("valid file-state keys required")
        return {key: self.read(key) for key in keys}

    def transact(self, key: str, operation: Callable[[State], tuple[State, object]]):
        if not callable(operation):
            raise ValueError("file-state operation required")
        state_path, lock_path = self._paths(key)
        with self._lock(lock_path):
            current = self._read_locked(state_path, key)
            updated, result = operation(current)
            if not isinstance(updated, dict):
                raise ValueError("file state must be a JSON object")
            try:
                encoded = json.dumps(
                    {"key": key, "state": updated}, ensure_ascii=False,
                    allow_nan=False, separators=(",", ":"), sort_keys=True,
                ).encode("utf-8")
            except (TypeError, ValueError, UnicodeError):
                raise ValueError("file state must be finite UTF-8 JSON") from None
            if len(encoded) > _MAX_STATE_BYTES:
                raise ValueError("file state exceeds local document budget")
            self._replace_locked(state_path, encoded)
            return result

    def _read_locked(self, path: Path, key: str) -> State:
        if not path.exists():
            return {}
        try:
            verify_private_file(path)
            if path.stat().st_size > _MAX_STATE_BYTES:
                raise ValueError("file state exceeds local document budget")
            raw = path.read_bytes()
            if len(raw) > _MAX_STATE_BYTES:
                raise ValueError("file state exceeds local document budget")
            envelope = json.loads(raw.decode("utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError, UnsafeLocalFile) as exc:
            raise ValueError("file state is unavailable or invalid") from exc
        if (not isinstance(envelope, dict) or set(envelope) != {"key", "state"}
                or envelope.get("key") != key or not isinstance(envelope.get("state"), dict)):
            raise ValueError("file state envelope is invalid")
        return envelope["state"]

    def _replace_locked(self, destination: Path, content: bytes) -> None:
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{destination.stem}.", suffix=".tmp", dir=self.directory,
        )
        temp_path = Path(temp_name)
        try:
            if os.name != "nt":
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb", closefd=True) as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "nt":
                # The directory is private and the temp file inherits its ACL.
                verify_private_file(temp_path)
            os.replace(temp_path, destination)
            if os.name != "nt":
                directory_fd = os.open(self.directory, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        except Exception as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            # A failure during replacement/fsync leaves commit status uncertain.
            raise CommitOutcomeUnknown("file state commit outcome is unknown") from exc

    class _Lock:
        def __init__(self, path: Path, timeout_seconds: float, thread_lock):
            self.path = path
            self.timeout_seconds = timeout_seconds
            self.thread_lock = thread_lock
            self.stream = None

        def __enter__(self):
            if not self.thread_lock.acquire(timeout=self.timeout_seconds):
                raise TimeoutError("timed out acquiring in-process file-state lock")
            descriptor = None
            try:
                flags = os.O_CREAT | os.O_RDWR
                if os.name != "nt":
                    flags |= getattr(os, "O_NOFOLLOW", 0)
                descriptor = os.open(self.path, flags, 0o600)
                self.stream = os.fdopen(descriptor, "r+b", buffering=0)
                descriptor = None  # ownership transferred to the stream
                verify_private_file(self.path)
                if os.name == "nt" and os.fstat(self.stream.fileno()).st_size == 0:
                    self.stream.write(b"\0")
                    self.stream.flush()
                self._acquire()
            except BaseException:
                try:
                    try:
                        if self.stream is not None:
                            self.stream.close()
                        elif descriptor is not None:
                            os.close(descriptor)
                    except Exception:
                        pass
                finally:
                    self.stream = None
                    self.thread_lock.release()
                raise
            return self

        def _acquire(self):
            deadline = time.monotonic() + self.timeout_seconds
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        self.stream.seek(0)
                        msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    return
                except (BlockingIOError, OSError):
                    if time.monotonic() >= deadline:
                        raise TimeoutError("timed out acquiring file-state lock") from None
                    time.sleep(0.025)

        def __exit__(self, exc_type, exc, traceback):
            if self.stream is None:
                return False
            try:
                if os.name == "nt":
                    import msvcrt
                    self.stream.seek(0)
                    msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
            finally:
                self.stream.close()
                self.stream = None
                self.thread_lock.release()
            return False

    def _lock(self, path: Path):
        lock_key = os.path.normcase(str(path))
        with _LOCKS_GUARD:
            thread_lock = _THREAD_LOCKS.setdefault(lock_key, threading.RLock())
        return self._Lock(path, self.timeout_seconds, thread_lock)


def file_atomic_state(directory: str | os.PathLike[str], *,
                      timeout_seconds: float = 10.0) -> AtomicStateStore:
    """Typed composition helper for the file-backed atomic-state port."""
    return FileAtomicStateStore(directory, timeout_seconds=timeout_seconds)
