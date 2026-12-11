"""Tests for the database-free local atomic state adapter."""

import multiprocessing
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.ports.atomic_state import CommitOutcomeUnknown
from app.storage.file_atomic_state import FileAtomicStateStore


def _increment_from_process(directory, amount):
    store = FileAtomicStateStore(directory)
    for _ in range(amount):
        store.transact("shared-ledger", lambda state: ({
            "count": state.get("count", 0) + 1,
        }, None))


def test_file_atomic_state_commits_and_survives_reopen(tmp_path):
    store = FileAtomicStateStore(tmp_path / "private-state")

    def increment(state):
        count = state.get("count", 0) + 1
        return {"count": count}, count

    assert store.transact("fetch-ledger", increment) == 1
    reopened = FileAtomicStateStore(tmp_path / "private-state")
    assert reopened.read("fetch-ledger") == {"count": 1}
    assert reopened.read_many(["fetch-ledger", "other"]) == {
        "fetch-ledger": {"count": 1}, "other": {},
    }


def test_file_atomic_state_serializes_concurrent_callers(tmp_path):
    directory = tmp_path / "private-state"
    stores = [FileAtomicStateStore(directory) for _ in range(8)]

    def increment(index):
        def operation(state):
            count = state.get("count", 0) + 1
            return {"count": count}, count
        return stores[index % len(stores)].transact("shared-ledger", operation)

    with ThreadPoolExecutor(max_workers=len(stores)) as pool:
        list(pool.map(increment, range(160)))

    assert FileAtomicStateStore(directory).read("shared-ledger") == {"count": 160}


def test_file_atomic_state_serializes_independent_processes(tmp_path):
    directory = tmp_path / "private-state"
    FileAtomicStateStore(directory)
    context = multiprocessing.get_context("spawn")
    workers = [context.Process(target=_increment_from_process, args=(directory, 20))
               for _ in range(2)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=20)
    assert all(worker.exitcode == 0 for worker in workers)
    assert FileAtomicStateStore(directory).read("shared-ledger") == {"count": 40}


@pytest.mark.parametrize("key", ["../state", "space key", "é", "x" * 129])
def test_file_atomic_state_rejects_invalid_key(tmp_path, key):
    store = FileAtomicStateStore(tmp_path / "private-state")
    with pytest.raises(ValueError, match="valid file-state key"):
        store.read(key)


def test_file_atomic_state_rejects_non_json_and_oversized_updates(tmp_path):
    store = FileAtomicStateStore(tmp_path / "private-state")
    with pytest.raises(ValueError, match="finite UTF-8 JSON"):
        store.transact("ledger", lambda _state: ({"bad": float("nan")}, None))
    with pytest.raises(ValueError, match="document budget"):
        store.transact("ledger", lambda _state: ({"payload": "x" * (4 * 1024 * 1024)}, None))
    assert store.read("ledger") == {}


def test_file_atomic_state_fails_closed_on_invalid_envelope(tmp_path):
    directory = tmp_path / "private-state"
    store = FileAtomicStateStore(directory)
    state_path, _lock_path = store._paths("ledger")
    state_path.write_text('{"key":"other","state":{}}', encoding="utf-8")

    with pytest.raises(ValueError, match="envelope is invalid"):
        store.read("ledger")


def test_file_atomic_state_surfaces_ambiguous_commit(tmp_path, monkeypatch):
    store = FileAtomicStateStore(tmp_path / "private-state")

    def fail_replace(_source, _destination):
        raise OSError("simulated filesystem failure")

    monkeypatch.setattr("app.storage.file_atomic_state.os.replace", fail_replace)
    with pytest.raises(CommitOutcomeUnknown):
        store.transact("ledger", lambda _state: ({"reserved": True}, None))
