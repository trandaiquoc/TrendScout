"""Stateless replay tests use the existing v5 unit-test series as input."""

from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import stateless as stateless_api
from app.api.stateless import router
from app.main import create_app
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


def test_stateless_algorithm_endpoint_reuses_v5_and_never_looks_up_storage():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")

    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/algorithms/source-trend-state", json={
            "source_id": "google_trends_top_terms",
            "keyword": "running belt",
            "metric": "relative_search_interest",
            "unit": "index_0_100",
            "analysis_date": "2026-11-29",
            "observations": _observations([10, 10, 10, 10, 15, 15, 15, 15]),
            "cohort_observations": [{
                "source_id": "google_trends_top_terms",
                "metric": "relative_search_interest",
                "unit": "index_0_100",
                "date": "2026-11-29",
                "geography": "DMA-1",
                "value": value,
                "keyword": keyword,
            } for keyword, value in (("running belt", 40), ("walking pad", 20), ("foam roller", 10))],
            "top_list_censored": True,
        })

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "COMPLETED"
    assert payload["storage"] == "NONE"
    assert payload["algorithm_id"] == "source-trend-state"
    assert payload["algorithm_version"] == "5"
    assert payload["result"]["state"] == "RISING"
    assert payload["result"]["change_metric"] == "relative_interest_point_change"
    assert not hasattr(app.state, "collection_service")


def test_stateless_algorithm_endpoint_rejects_extra_fields_and_oversized_series():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    base = {
        "source_id": "google_trends_top_terms", "keyword": "term",
        "metric": "relative_search_interest", "unit": "index_0_100",
        "analysis_date": "2026-11-29", "observations": _observations([10] * 8),
    }
    with TestClient(app) as client:
        extra = client.post("/api/v1/stateless/algorithms/source-trend-state", json={**base, "path": "../outside"})
        oversized = client.post("/api/v1/stateless/algorithms/source-trend-state", json={
            **base, "observations": _observations([10] * 15_001),
        })
    assert extra.status_code == 422
    assert oversized.status_code == 422


def test_stateless_algorithm_endpoint_accepts_live_sized_cohort_rows():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    cohort = [{
        "source_id": "google_trends_top_terms", "metric": "relative_search_interest",
        "unit": "index_0_100", "date": "2026-11-29", "geography": f"DMA-{index}",
        "keyword": f"term {index}", "value": index % 100,
    } for index in range(10_550)]
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/algorithms/source-trend-state", json={
            "source_id": "google_trends_top_terms", "keyword": "term 1",
            "metric": "relative_search_interest", "unit": "index_0_100",
            "analysis_date": "2026-11-29", "observations": _observations([10] * 8),
            "cohort_observations": cohort, "top_list_censored": True,
        })
    assert response.status_code == 200
    assert response.json()["algorithm_version"] == "5"


def test_stateless_algorithm_endpoint_rejects_cohort_above_bounded_limit():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    cohort = [{
        "source_id": "google_trends_top_terms", "metric": "relative_search_interest",
        "unit": "index_0_100", "date": "2026-11-29", "geography": f"DMA-{index}",
        "keyword": f"term {index}", "value": index % 100,
    } for index in range(15_001)]
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/algorithms/source-trend-state", json={
            "source_id": "google_trends_top_terms", "keyword": "term 1",
            "metric": "relative_search_interest", "unit": "index_0_100",
            "analysis_date": "2026-11-29", "observations": _observations([10] * 8),
            "cohort_observations": cohort, "top_list_censored": True,
        })
    assert response.status_code == 422


def test_stateless_collection_top_hot_reuses_comparable_ranking_without_storage():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    fetched = datetime.now(timezone.utc).isoformat()
    now = datetime.now(timezone.utc).date().isoformat()
    records = [{
        "id": f"keyword-{index}", "keyword": f"topic {index}",
        "source": "wikimedia_pageviews_top_per_country", "data_mode": "SYNTHETIC",
        "eligible": True, "observed_at": now,
        "evidence": {"views_ceil": index * 100, "snapshot_status": "SUCCESS",
                     "fetched_at": fetched, "observation_date": now,
                     "country_scope": "US_TOP_PAGES", "project": "en.wikipedia"},
    } for index in range(1, 4)]
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/collections/top-hot", json={
            "collection_id": "collection-a", "collection_name": "Outdoor",
            "records": records,
        })

    assert response.status_code == 200
    payload = response.json()
    assert payload["storage"] == "NONE"
    assert payload["status"] == "AVAILABLE"
    assert payload["cohorts"][0]["support_count"] == 3
    assert payload["cohorts"][0]["items"][0]["keyword"] == "topic 3"
    assert payload["trend_status"] == "INSUFFICIENT_BASELINE"
    assert not hasattr(app.state, "collection_service")


def test_stateless_product_eligibility_batch_reuses_generalized_screen_and_enforces_bounds():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/product-eligibility/batch", json={"items": [
            {"id": "wood", "keyword": "bamboo", "categories": []},
            {"id": "event", "keyword": "winter storm", "categories": []},
            {"id": "movie", "keyword": "popular movie", "categories": ["entertainment.film"]},
        ]})
        oversized = client.post("/api/v1/stateless/product-eligibility/batch", json={"items": [
            {"id": f"kw-{index}", "keyword": f"keyword {index}", "categories": []}
            for index in range(251)
        ]})
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "COMPLETED"
    assert payload["items"][0]["status"] == "POTENTIAL_PRODUCT_CATEGORY"
    assert payload["items"][0]["opportunity_type"] == "MATERIAL_APPLICATION_HYPOTHESIS"
    assert payload["items"][1]["status"] == "POTENTIAL_PRODUCT_CATEGORY"
    assert payload["items"][2]["status"] == "NOT_PRODUCT_CANDIDATE"
    assert oversized.status_code == 422


def test_stateless_collection_top_hot_rejects_oversized_nested_evidence(monkeypatch):
    monkeypatch.setattr(stateless_api, "MAX_COLLECTION_TOP_HOT_REQUEST_BYTES", 256)
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/collections/top-hot", json={
            "collection_id": "collection-a", "collection_name": "Outdoor",
            "records": [{
                "id": "keyword-a", "keyword": "topic", "source": "wikimedia",
                "data_mode": "SYNTHETIC", "evidence": {"padding": "x" * 512},
            }],
        })
    assert response.status_code == 422
    assert "8 MiB limit" in response.text


def test_official_youtube_csv_import_uses_existing_parser_and_returns_workspace_records():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    csv_text = "Category: all\nTOP\nzero,0\nterm,25\nRISING\nterm,+50%\nnew query,Breakout\n"
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/imports/youtube-trends-csv", json={
            "csv_text": csv_text,
            "period_start": "2026-12-04",
            "period_end": "2026-12-10",
            "language_scope": "unknown",
        })

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "PARSED"
    assert payload["storage"] == "NONE"
    assert payload["automatic_fetch"] is False
    assert payload["query_count"] == 3
    records = {item["keyword"]: item for item in payload["records"]}
    assert records["zero"]["top"]["relative_search_interest"] == 0
    assert records["term"]["rising"]["provider_growth_percent"] == 50
    assert records["new query"]["rising"]["breakout"] is True
    assert len({item["id"] for item in payload["records"]}) == 3
    assert not hasattr(app.state, "collection_service")


def test_official_youtube_csv_import_rejects_invalid_scope_and_never_persists():
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    app.state.settings = SimpleNamespace(environment_profile="test")
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/imports/youtube-trends-csv", json={
            "csv_text": "TOP\nterm,20\nRISING\nterm,+10%\n",
            "period_start": "2026-12-04",
            "period_end": "2026-12-10",
            "language_scope": "unknown",
            "database_path": "../invalid",
        })

    assert response.status_code == 422
    assert not hasattr(app.state, "collection_service")


def test_application_starts_without_database_environment_for_stateless_runtime():
    app = create_app(settings=Settings.from_environment({}))
    with TestClient(app, base_url="http://localhost") as client:
        health = client.get("/api/health")
        algorithm = client.post("/api/v1/stateless/algorithms/source-trend-state", json={
            "source_id": "google_trends_top_terms", "keyword": "term",
            "metric": "relative_search_interest", "unit": "index_0_100",
            "analysis_date": "2026-11-29", "observations": _observations([10] * 8),
        })
    assert health.status_code == 200
    assert algorithm.status_code == 200
    assert algorithm.json()["storage"] == "NONE"
    assert app.state.postgres_analysis_storage is None
