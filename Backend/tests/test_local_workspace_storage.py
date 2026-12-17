from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api import local_workspace_storage as storage
from app.local_workspace_main import create_local_workspace_app


@pytest.fixture
def workspace_test_root():
    repo = Path(__file__).resolve().parents[2]
    root = repo / "data" / "test" / ".local-workspace-storage" / uuid.uuid4().hex
    root.mkdir(parents=True)
    try:
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)
        try:
            root.parent.rmdir()
        except OSError:
            pass


def _client(monkeypatch, workspace_test_root):
    data = workspace_test_root / "repo" / "data"
    data.mkdir(parents=True)
    config_file = workspace_test_root / "user-config" / "workspace.json"
    config_file.parent.mkdir()
    monkeypatch.setattr(storage, "_repository_root", lambda: data.parent)
    monkeypatch.setattr(storage, "_config_file", lambda: config_file)
    app = create_local_workspace_app(enable_live_fetch=False)
    return TestClient(app, base_url="http://127.0.0.1"), data, config_file


def _workspace_headers(path: Path):
    return {"X-TrendScout-Workspace-Path": str(path)}


def test_workspace_config_and_storage_round_trip_on_real_filesystem(monkeypatch, workspace_test_root):
    client, data, config_file = _client(monkeypatch, workspace_test_root)

    configured = client.get("/api/v1/local-workspace/storage/config")
    assert configured.status_code == 200
    assert configured.json()["path"] == str(data / "Workspace")
    assert json.loads(config_file.read_text())["path"] == str(data / "Workspace")

    saved = client.put("/api/v1/local-workspace/storage/config", json={"path": str(data / "T10")})
    assert saved.status_code == 200
    assert saved.json()["status"] == "NOT_INITIALIZED"

    headers = _workspace_headers(data / "T10")
    assert client.post("/api/v1/local-workspace/storage/directory", params={"path": "records"},
                       headers=headers).status_code == 200
    wrote = client.put("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"},
                       content=b'{"workspace_id":"synthetic"}', headers=headers)
    assert wrote.status_code == 200
    read = client.get("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"},
                      headers=headers)
    assert read.content == b'{"workspace_id":"synthetic"}'
    assert client.get("/api/v1/local-workspace/storage/entries", params={"path": ""},
                      headers=headers).json()["entries"]


def test_derived_index_uses_its_32_mib_bound_while_other_files_remain_8_mib(
        monkeypatch, workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    workspace = data / "T10"
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(workspace)}).status_code == 200
    headers = _workspace_headers(workspace)
    monkeypatch.setattr(storage, "_MAX_FILE_BYTES", 16)
    monkeypatch.setattr(storage, "_MAX_INDEX_FILE_BYTES", 64)
    content = b"x" * 17

    index_write = client.put("/api/v1/local-workspace/storage/file",
                             params={"path": "indexes/current.json"},
                             content=content, headers=headers)
    assert index_write.status_code == 200
    index_read = client.get("/api/v1/local-workspace/storage/file",
                            params={"path": "indexes/current.json"}, headers=headers)
    assert index_read.status_code == 200
    assert index_read.content == content

    oversized_record_write = client.put("/api/v1/local-workspace/storage/file",
                                        params={"path": "records/keyword/undated/large.json"},
                                        content=content, headers=headers)
    assert oversized_record_write.status_code == 413

    oversized_index = b"x" * 65
    rejected_index = client.put("/api/v1/local-workspace/storage/file",
                                params={"path": "indexes/current.json"},
                                content=oversized_index, headers=headers)
    assert rejected_index.status_code == 413


def test_workspace_config_rejects_outside_data_without_creating_it(monkeypatch, workspace_test_root):
    client, _data, _config = _client(monkeypatch, workspace_test_root)
    outside = workspace_test_root / "outside" / "workspace"

    result = client.put("/api/v1/local-workspace/storage/config", json={"path": str(outside)})

    assert result.status_code == 422
    assert not outside.exists()


def test_workspace_storage_rejects_traversal_and_symlink_escape(monkeypatch, workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(data / "T10")}).status_code == 200
    (data / "T10" / "workspace.json").write_text("{}", encoding="utf-8")

    headers = _workspace_headers(data / "T10")
    traversal = client.get("/api/v1/local-workspace/storage/file", params={"path": "../secret"},
                           headers=headers)
    assert traversal.status_code == 422

    outside = workspace_test_root / "outside"
    outside.mkdir()
    try:
        (data / "T10" / "escape").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        return
    escaped = client.get("/api/v1/local-workspace/storage/entries", params={"path": "escape"},
                         headers=headers)
    assert escaped.status_code == 403


def test_workspace_record_batch_reads_only_workspace_record_paths(monkeypatch, workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    workspace = data / "T10"
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(workspace)}).status_code == 200
    record_path = "records/keyword/2026-12-15/kw-1." + "a" * 32 + ".json"
    file = workspace / record_path
    file.parent.mkdir(parents=True)
    file.write_text('{"type":"keyword","id":"kw-1"}', encoding="utf-8")

    original_configured_root = storage._configured_root
    root_reads = 0

    def count_root_reads(*, create_default=True):
        nonlocal root_reads
        root_reads += 1
        return original_configured_root(create_default=create_default)

    monkeypatch.setattr(storage, "_configured_root", count_root_reads)

    headers = _workspace_headers(workspace)
    result = client.post("/api/v1/local-workspace/storage/records", json={"paths": [record_path]},
                         headers=headers)
    assert result.status_code == 200
    assert result.json()["records"][record_path] == '{"type":"keyword","id":"kw-1"}'
    assert root_reads == 1

    traversal = client.post("/api/v1/local-workspace/storage/records", json={"paths": ["../outside"]},
                            headers=headers)
    assert traversal.status_code == 422


def test_workspace_record_batch_reads_are_parallel_but_bounded(monkeypatch, workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    workspace = data / "T10"
    workspace.mkdir()
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(workspace)}).status_code == 200
    record_paths = []
    for number in range(16):
        record_id = f"kw-{number}"
        relative = f"records/keyword/2026-12-15/{record_id}." + f"{number + 1:032x}" + ".json"
        file = workspace / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"type": "keyword", "id": record_id}), encoding="utf-8")
        record_paths.append(relative)

    original_resolve = storage._resolve
    guard = threading.Lock()
    in_flight = 0
    maximum_in_flight = 0

    def delayed_resolve(path, **kwargs):
        nonlocal in_flight, maximum_in_flight
        with guard:
            in_flight += 1
            maximum_in_flight = max(maximum_in_flight, in_flight)
        try:
            time.sleep(0.01)
            return original_resolve(path, **kwargs)
        finally:
            with guard:
                in_flight -= 1

    monkeypatch.setattr(storage, "_resolve", delayed_resolve)
    response = client.post("/api/v1/local-workspace/storage/records", json={"paths": record_paths},
                           headers=_workspace_headers(workspace))

    assert response.status_code == 200
    assert len(response.json()["records"]) == len(record_paths)
    assert 1 < maximum_in_flight <= 32


def test_fetch_lookup_validates_all_candidate_records_and_returns_only_matching_evidence(
        monkeypatch, workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    workspace = data / "T10"
    workspace.mkdir()
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(workspace)}).status_code == 200
    candidates = []
    for number, fetch_id in enumerate(("fetch-target", "fetch-other")):
        record = json.dumps({"type": "source_observation", "id": f"obs-{number}",
                             "fetch_id": fetch_id, "value": number}, separators=(",", ":"))
        digest = hashlib.sha256(record.encode()).hexdigest()
        relative = f"records/source_observation/2026-12-15/obs-{number}." + f"{number + 1:032x}" + ".json"
        file = workspace / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(record, encoding="utf-8")
        candidates.append({"path": relative, "id": f"obs-{number}", "sha256": digest,
                           "byte_length": len(record.encode())})

    headers = _workspace_headers(workspace)
    response = client.post("/api/v1/local-workspace/storage/records/by-fetch-id",
                           json={"fetch_id": "fetch-target", "records": candidates}, headers=headers)
    assert response.status_code == 200
    assert list(response.json()["records"]) == [candidates[0]["path"]]
    assert {item["fetch_id"] for item in response.json()["fetch_index"]} == {
        "fetch-target", "fetch-other"}

    candidates[0]["sha256"] = "0" * 64
    corrupt = client.post("/api/v1/local-workspace/storage/records/by-fetch-id",
                          json={"fetch_id": "fetch-target", "records": candidates}, headers=headers)
    assert corrupt.status_code == 409
    assert corrupt.json()["detail"]["code"] == "WORKSPACE_RECORD_CHECKSUM_MISMATCH"


def test_source_summary_reads_are_integrity_checked_and_return_only_summary_fields(monkeypatch,
                                                                                   workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    workspace = data / "T10"
    workspace.mkdir()
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(workspace)}).status_code == 200
    record = json.dumps({"type": "source_observation", "id": "obs-1", "fetch_id": "private-fetch",
                         "source_id": "wikimedia", "observation_date": "2026-12-15",
                         "collected_at": "2026-12-16T00:00:00Z", "data_mode": "LIVE",
                         "provider_metric_source": "wikimedia_aqs",
                         "metric": "views_ceil", "unit": "approx_pageviews_upper_bound",
                         "value": 0, "keyword_id": "keyword-1", "geography": "US"}, separators=(",", ":"))
    relative = "records/source_observation/2026-12-15/obs-1." + "a" * 32 + ".json"
    file = workspace / relative
    file.parent.mkdir(parents=True)
    file.write_text(record, encoding="utf-8")
    descriptor = {"path": relative, "id": "obs-1", "sha256": hashlib.sha256(record.encode()).hexdigest(),
                  "byte_length": len(record.encode())}

    response = client.post("/api/v1/local-workspace/storage/records/source-summary",
                           json={"records": [descriptor]}, headers=_workspace_headers(workspace))
    assert response.status_code == 200
    assert response.json()["records"] == [{
        "id": "obs-1", "source_id": "wikimedia", "observation_date": "2026-12-15",
        "collected_at": "2026-12-16T00:00:00Z", "data_mode": "LIVE", "metric": "views_ceil",
        "unit": "approx_pageviews_upper_bound", "value": 0, "keyword_id": "keyword-1",
        "geography": "US", "provider_metric_source": "wikimedia_aqs",
    }]
    assert "fetch_id" not in response.json()["records"][0]


def test_stale_workspace_handle_cannot_read_the_new_configured_workspace(monkeypatch,
                                                                          workspace_test_root):
    client, data, _config = _client(monkeypatch, workspace_test_root)
    old_root = data / "Old"
    new_root = data / "New"
    for root, workspace_id in ((old_root, "old-workspace"), (new_root, "new-workspace")):
        root.mkdir()
        (root / "workspace.json").write_text(json.dumps({"workspace_id": workspace_id}), encoding="utf-8")
    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(old_root)}).status_code == 200
    stale_headers = _workspace_headers(old_root)
    original = client.get("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"},
                          headers=stale_headers)
    assert original.status_code == 200
    assert json.loads(original.content)["workspace_id"] == "old-workspace"

    assert client.put("/api/v1/local-workspace/storage/config", json={"path": str(new_root)}).status_code == 200

    stale_read = client.get("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"},
                            headers=stale_headers)
    stale_batch = client.post("/api/v1/local-workspace/storage/records",
                              json={"paths": ["records/keyword/undated/x." + "a" * 32 + ".json"]},
                              headers=stale_headers)
    current_read = client.get("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"},
                              headers=_workspace_headers(new_root))

    assert stale_read.status_code == 409
    assert stale_read.json()["detail"]["code"] == "WORKSPACE_CONFIG_CHANGED"
    assert stale_batch.status_code == 409
    assert current_read.status_code == 200
    assert json.loads(current_read.content)["workspace_id"] == "new-workspace"
