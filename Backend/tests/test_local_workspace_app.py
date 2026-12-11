"""The local workspace entrypoint serves browser files and stateless compute only."""

from datetime import date, timedelta

from fastapi.testclient import TestClient

from app.local_workspace_main import create_local_workspace_app
from app.settings import Settings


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


def test_local_workspace_entrypoint_serves_ui_without_composing_legacy_stores():
    app = create_local_workspace_app(settings=Settings.from_environment({}))
    assert not hasattr(app.state, "postgres_analysis_storage")
    assert not hasattr(app.state, "collection_service")

    with TestClient(app, base_url="http://localhost") as client:
        home = client.get("/")
        asset = client.get("/modules/workspace-storage.js")
        spa_route = client.get("/keywords")
        legacy_api = client.get("/api/v1/collections")

    assert home.status_code == 200
    assert "TrendScout" in home.text
    assert asset.status_code == 200
    assert "queryWorkspaceRecords" in asset.text
    assert spa_route.status_code == 200
    assert "TrendScout" in spa_route.text
    assert legacy_api.status_code == 404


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
