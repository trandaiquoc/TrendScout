from __future__ import annotations

import json
import shutil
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


def test_workspace_config_and_storage_round_trip_on_real_filesystem(monkeypatch, workspace_test_root):
    client, data, config_file = _client(monkeypatch, workspace_test_root)

    configured = client.get("/api/v1/local-workspace/storage/config")
    assert configured.status_code == 200
    assert configured.json()["path"] == str(data / "Workspace")
    assert json.loads(config_file.read_text())["path"] == str(data / "Workspace")

    saved = client.put("/api/v1/local-workspace/storage/config", json={"path": str(data / "T10")})
    assert saved.status_code == 200
    assert saved.json()["status"] == "NOT_INITIALIZED"

    assert client.post("/api/v1/local-workspace/storage/directory", params={"path": "records"}).status_code == 200
    wrote = client.put("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"}, content=b'{"workspace_id":"synthetic"}')
    assert wrote.status_code == 200
    read = client.get("/api/v1/local-workspace/storage/file", params={"path": "workspace.json"})
    assert read.content == b'{"workspace_id":"synthetic"}'
    assert client.get("/api/v1/local-workspace/storage/entries", params={"path": ""}).json()["entries"]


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

    traversal = client.get("/api/v1/local-workspace/storage/file", params={"path": "../secret"})
    assert traversal.status_code == 422

    outside = workspace_test_root / "outside"
    outside.mkdir()
    try:
        (data / "T10" / "escape").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        return
    escaped = client.get("/api/v1/local-workspace/storage/entries", params={"path": "escape"})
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

    result = client.post("/api/v1/local-workspace/storage/records", json={"paths": [record_path]})
    assert result.status_code == 200
    assert result.json()["records"][record_path] == '{"type":"keyword","id":"kw-1"}'
    assert root_reads == 1

    traversal = client.post("/api/v1/local-workspace/storage/records", json={"paths": ["../outside"]})
    assert traversal.status_code == 422
