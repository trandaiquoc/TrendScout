"""The local workspace entrypoint serves browser files and stateless compute only."""

import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import local_workspace_main
from app.api import local_workspace_fetch
from app.local_workspace_main import create_local_workspace_app
from app.settings import Settings
from app.sources.catalog import GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID


def _observations(values, latest=date(2026, 11, 29)):
    start = latest - timedelta(days=7 * (len(values) - 1))
    return [{
        "source_id": "google_trends_top_terms",
        "metric": "relative_search_interest",
        "unit": "index_0_100",
        "date": (start + timedelta(days=7 * index)).isoformat(),
        "geography": "DMA-1",
        "value": value,
    } for index, value in enumerate(values)]


def test_default_local_workspace_loads_environment_before_settings(monkeypatch):
    events = []

    class SettingsBoundary:
        @staticmethod
        def from_environment(environment):
            assert events == ["load-env"]
            assert environment["TREND_SCOUT_POSTGRES_RUNTIME_ENABLED"] == "false"
            return Settings.from_environment({})

    monkeypatch.setattr(local_workspace_main, "_load_local_workspace_environment",
                        lambda: events.append("load-env"))
    monkeypatch.setattr(local_workspace_main, "Settings", SettingsBoundary)

    local_workspace_main.create_local_workspace_app()

    assert events == ["load-env"]


def test_local_workspace_runtime_imports_without_database_clients():
    backend = Path(__file__).resolve().parents[1]
    code = """
import sys
from app.local_workspace_main import create_local_workspace_app
from app.settings import Settings

app = create_local_workspace_app(settings=Settings.from_environment({}))
for name in ("postgres_analysis_storage", "collection_service", "database", "db"):
    assert not hasattr(app.state, name), name
for prefix in ("sqlalchemy", "psycopg", "psycopg2", "sqlite3", "prisma",
               "google.cloud.firestore", "firebase_admin"):
    assert not any(name == prefix or name.startswith(prefix + ".") for name in sys.modules), prefix
print("database-independent")
"""
    environment = os.environ.copy()
    for key in list(environment):
        if key.startswith(("DATABASE", "POSTGRES", "PRISMA", "TREND_SCOUT_", "TRENDSCOUT_")):
            environment.pop(key)
    environment.pop("VERCEL", None)
    environment["DATABASE_URL"] = "postgresql://unused.invalid/no-connect"
    environment["POSTGRES_URL"] = "postgresql://unused.invalid/no-connect"
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=backend, env=environment,
        check=True, capture_output=True, text=True, timeout=30,
    )
    assert result.stdout.strip() == "database-independent"


def test_local_workspace_entrypoint_serves_ui_without_composing_legacy_stores():
    app = create_local_workspace_app(settings=Settings.from_environment({}))
    assert not hasattr(app.state, "postgres_analysis_storage")
    assert not hasattr(app.state, "collection_service")

    with TestClient(app, base_url="http://localhost") as client:
        home = client.get("/")
        asset = client.get("/modules/workspace-storage.js")
        spa_route = client.get("/keywords")
        robots = client.get("/robots.txt")
        source_capabilities = client.get("/api/v1/capabilities")
        algorithm_catalog = client.get("/api/v1/algorithms")
        legacy_api = client.get("/api/v1/collections")
        local_capabilities = client.get("/api/v1/local-workspace/capabilities")

    assert home.status_code == 200
    assert "TrendScout" in home.text
    assert home.headers["x-content-type-options"] == "nosniff"
    assert home.headers["x-frame-options"] == "DENY"
    assert home.headers["referrer-policy"] == "no-referrer"
    assert home.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
    assert asset.status_code == 200
    assert asset.headers["cache-control"] == "no-cache"
    assert asset.headers["x-content-type-options"] == "nosniff"
    assert "queryWorkspaceRecords" in asset.text
    assert spa_route.status_code == 200
    assert "TrendScout" in spa_route.text
    assert robots.status_code == 200
    assert robots.headers["content-type"].startswith("text/plain")
    assert robots.text == "User-agent: *\nDisallow: /\n"
    assert source_capabilities.status_code == 200
    assert source_capabilities.headers["cache-control"] == "no-store"
    assert source_capabilities.json()["fetch_enabled"] is False
    assert algorithm_catalog.status_code == 200
    assert algorithm_catalog.json()["evaluation_status"] == "NOT_YET_EVALUATED"
    assert algorithm_catalog.json()["algorithms"]
    assert source_capabilities.json()["data_mode"] is None
    assert all(not source["enabled_for_current_operation"]
               for source in source_capabilities.json()["sources"])
    wikimedia = next(source for source in source_capabilities.json()["sources"]
                     if source["source_id"] == "wikimedia_pageviews_top_per_country")
    assert wikimedia["local_live_verification_status"] == "LOCAL_LIVE_VERIFIED"
    assert {source["source_id"] for source in source_capabilities.json()["manual_import_sources"]} >= {
        "google_trends_youtube_search",
    }
    assert legacy_api.status_code == 404
    assert local_capabilities.status_code == 200
    assert local_capabilities.headers["cache-control"] == "no-store"
    assert local_capabilities.headers["x-frame-options"] == "DENY"
    assert local_capabilities.json()["database_dependency"] == "NONE"
    assert local_capabilities.json()["fetch"]["available"] is False


def test_local_source_capabilities_reflect_the_guarded_live_composition():
    app = create_local_workspace_app(settings=Settings.from_environment({}))
    policy = SimpleNamespace(
        enabled=True,
        enabled_sources=frozenset({GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID}),
    )
    with TestClient(app, base_url="http://localhost") as client:
        app.state.distributed_public_fetch = SimpleNamespace(
            normal_google_live=True,
            data_mode="LIVE",
            admission=SimpleNamespace(policy=policy),
        )
        response = client.get("/api/v1/capabilities")

    assert response.status_code == 200
    capabilities = response.json()
    assert capabilities["fetch_enabled"] is True
    assert capabilities["data_mode"] == "LIVE"
    assert capabilities["allowed_operations"]["fetch"] is True
    assert capabilities["source_selection_supported"] is False
    assert capabilities["local_live_demo"] is True
    enabled = {source["source_id"] for source in capabilities["sources"]
               if source["enabled_for_current_operation"]}
    assert enabled == {GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID}
    google = next(source for source in capabilities["sources"]
                  if source["source_id"] == GOOGLE_SOURCE_ID)
    assert google["local_live_verification_status"] == "LOCAL_LIVE_VERIFIED"
    assert capabilities["google_workflow"]["live_verified"] is True
    assert all(source["operational_readiness"] == "AVAILABLE"
               for source in capabilities["sources"]
               if source["source_id"] in enabled)


def test_local_workspace_entrypoint_runs_v5_with_database_environment_omitted():
    app = create_local_workspace_app(settings=Settings.from_environment({}))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/algorithms/source-trend-state", json={
            "source_id": "google_trends_top_terms",
            "keyword": "running belt",
            "metric": "relative_search_interest",
            "unit": "index_0_100",
            "analysis_date": "2026-11-29",
            "observations": _observations([10, 10, 10, 10, 15, 15, 15, 15]),
            "top_list_censored": True,
        })

    assert response.status_code == 200
    assert response.json()["status"] == "COMPLETED"
    assert response.json()["storage"] == "NONE"


def test_file_workspace_fetch_routes_stay_closed_outside_local_live_profile():
    app = create_local_workspace_app(settings=Settings.from_environment({
        "TREND_SCOUT_ENVIRONMENT": "test",
    }))
    with TestClient(app, base_url="http://localhost") as client:
        submit = client.post("/api/v1/local-workspace/fetches", json={
            "idempotency_key": "workspace-fetch-key-0001",
        })
        status = client.get(f"/api/v1/local-workspace/fetches/{'a' * 32}")

    assert submit.status_code == 404
    assert submit.json()["detail"]["code"] == "LOCAL_WORKSPACE_FETCH_ONLY"
    assert status.status_code == 404
    assert status.json()["detail"]["code"] == "LOCAL_WORKSPACE_FETCH_ONLY"


def test_local_fetch_can_submit_explicit_bigquery_only_scope(monkeypatch):
    submitted = {}

    class Distributed:
        normal_google_live = True
        data_mode = "LIVE"
        admission = SimpleNamespace(policy=SimpleNamespace(
            enabled=True,
            enabled_sources=frozenset({GOOGLE_SOURCE_ID, WIKIMEDIA_SOURCE_ID}),
        ))

        def submit(self, key, **kwargs):
            submitted.update(key=key, **kwargs)
            return {"job_id": "a" * 32, "status": "COMPLETED", "result": "NEW"}

    monkeypatch.setattr(local_workspace_fetch, "_local_request", lambda _request: True)
    monkeypatch.setattr(local_workspace_fetch, "_distributed", lambda _request: Distributed())
    app = create_local_workspace_app(settings=Settings.from_environment({
        "TREND_SCOUT_ENVIRONMENT": "local", "TREND_SCOUT_RUN_MODE": "live",
    }))
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/local-workspace/fetches", json={
            "idempotency_key": "bigquery-only-submit-0001",
            "provider_scope": "BIGQUERY_ONLY",
        }, headers={"Origin": "http://localhost"})

    assert response.status_code == 202
    assert response.json()["sources"] == [GOOGLE_SOURCE_ID]
    assert response.json()["provider_scope"] == "BIGQUERY_ONLY"
    assert submitted["source_ids"] == [GOOGLE_SOURCE_ID]
    assert submitted["google_provider_scope"] == "BIGQUERY_ONLY"


def test_local_product_ideas_can_be_saved_and_read_back(monkeypatch):
    class AIService:
        def capabilities(self):
            return {"enabled": True, "data_profile": "PUBLIC_DATA",
                    "provider": "GroqCloud"}

        def save_product_idea(self, job_id, recommendation_index):
            assert job_id == "ai_job_palo_santo"
            assert recommendation_index == 0
            return {"id": "a" * 32, "source_ref": f"{job_id}:0", "status": "SAVED"}

        def list_product_ideas(self, *, query, limit, offset):
            assert query == "palo"
            assert limit == 10
            assert offset == 0
            return {"items": [{"id": "a" * 32, "source_ref": "ai_job_palo_santo:0",
                               "status": "SAVED"}], "total": 1, "next_offset": None}

    app = create_local_workspace_app(settings=Settings.from_environment({
        "TREND_SCOUT_ENVIRONMENT": "local", "TREND_SCOUT_RUN_MODE": "live",
    }))
    app.state.local_ai_service = AIService()
    with TestClient(app, base_url="http://localhost") as client:
        capabilities = client.get("/api/v1/ai/capabilities", headers={
            "Origin": "http://localhost",
        })
        saved = client.post("/api/v1/ai/product-ideas", json={
            "job_id": "ai_job_palo_santo", "recommendation_index": 0,
        }, headers={"Origin": "http://localhost"})
        readback = client.get("/api/v1/ai/product-ideas?q=palo&limit=10", headers={
            "Origin": "http://localhost",
        })

    assert capabilities.status_code == 200
    assert capabilities.json()["enabled"] is True
    assert saved.status_code == 201
    assert saved.json()["status"] == "SAVED"
    assert readback.status_code == 200
    assert readback.json()["total"] == 1
    assert readback.json()["items"][0]["source_ref"] == "ai_job_palo_santo:0"


def test_local_ai_jobs_use_file_checkpoint_and_survive_app_restart(tmp_path):
    state_directory = tmp_path / "ai-state"
    app = create_local_workspace_app(settings=Settings.from_environment({}),
                                    ai_state_directory=state_directory)
    with TestClient(app, base_url="http://localhost") as client:
        empty = client.get("/api/v1/ai/jobs")
        assert empty.status_code == 200
        job = app.state.local_ai_service._new_job(
            task="classification", ids=["synthetic-keyword"],
            request_digest="a" * 64, idempotency_key="workspace-classify-001",
            constraints={"preview": True},
        )
        job_id = job["job"]["job_id"]
        app.state.local_ai_service._update_job(
            job_id, status="DEFERRED", lease_token=None, lease_until=None,
        )
        listed = client.get("/api/v1/ai/jobs", params={"task": "classification"})
        assert listed.status_code == 200
        assert listed.json()["items"][0]["job_id"] == job_id

    restarted = create_local_workspace_app(settings=Settings.from_environment({}),
                                          ai_state_directory=state_directory)
    with TestClient(restarted, base_url="http://localhost") as client:
        recovered = client.get(f"/api/v1/ai/jobs/{job_id}")

    assert recovered.status_code == 200
    assert recovered.json()["status"] == "DEFERRED"
    assert recovered.json()["can_resume"] is True


def test_local_ai_routes_reject_cross_site_origins_and_proxy_headers(tmp_path):
    app = create_local_workspace_app(settings=Settings.from_environment({}),
                                    ai_state_directory=tmp_path / "ai-state")
    with TestClient(app, base_url="http://localhost") as client:
        cross_site = client.get("/api/v1/ai/jobs", headers={"Origin": "http://attacker.example"})
        cross_site_capabilities = client.get(
            "/api/v1/capabilities", headers={"Origin": "http://attacker.example"},
        )
        forwarded = client.get("/api/v1/ai/jobs", headers={"X-Forwarded-Host": "localhost"})

    assert cross_site.status_code == 403
    assert cross_site.json()["detail"]["code"] == "ORIGIN_NOT_ALLOWED"
    assert cross_site.headers["cache-control"] == "no-store"
    assert cross_site_capabilities.status_code == 403
    assert cross_site_capabilities.json()["detail"]["code"] == "ORIGIN_NOT_ALLOWED"
    assert forwarded.status_code == 403
    assert forwarded.json()["detail"]["code"] == "UNTRUSTED_PROXY_HEADERS"
    assert forwarded.headers["cache-control"] == "no-store"
    assert not hasattr(app.state, "local_ai_service")
