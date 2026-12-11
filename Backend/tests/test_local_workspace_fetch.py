"""The local workspace fetch endpoint is exercised with explicitly synthetic adapter output."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.local_workspace_main import create_local_workspace_app
from app.models.observations import DatasetSnapshot, FetchStatus, PageObservation
from app.settings import Settings
from app.sources.catalog import WIKIMEDIA_SOURCE_ID


class SyntheticWikimediaAdapter:
    data_mode = "SYNTHETIC"

    def __init__(self, *, settings):
        self.settings = settings

    async def fetch_day(self, observation_date):
        fetched_at = datetime.now(timezone.utc)
        snapshot = DatasetSnapshot(
            source=WIKIMEDIA_SOURCE_ID, country_scope="US", access="all-access",
            observation_date=observation_date, fetched_at=fetched_at,
            fetch_status=FetchStatus.SUCCESS, http_status=200, item_count=1,
            request_url=f"https://wikimedia.example/{observation_date}", request_count=1,
        )
        rows = [PageObservation(
            source=WIKIMEDIA_SOURCE_ID, country_scope="US", access="all-access",
            observation_date=observation_date, project="en.wikipedia", article_original="Reusable_Bags",
            article_display="Reusable Bags", canonical_keyword="Reusable Bags", views_ceil=1234,
            provider_rank=1, fetched_at=fetched_at,
            source_url="https://en.wikipedia.org/wiki/Reusable_Bags",
            quality_flags=("TOP_LIST_ONLY", "VIEWS_APPROXIMATE"),
        )]
        return snapshot, rows


def test_local_wikimedia_fetch_returns_scoped_records_without_server_storage():
    app = create_local_workspace_app(settings=Settings.from_environment({"TREND_SCOUT_ENVIRONMENT": "test"}))
    app.state.wikimedia_adapter_factory = SyntheticWikimediaAdapter
    observation_date = datetime.now(timezone.utc).date() - timedelta(days=1)
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/sources/wikimedia/daily", json={
            "observation_date": observation_date.isoformat(),
        })

    assert response.status_code == 200
    payload = response.json()
    assert payload["storage"] == "NONE"
    assert payload["data_mode"] == "SYNTHETIC"
    assert payload["fetch_run"]["status"] == "SUCCESS"
    assert payload["source_snapshot"]["geography"] == "US"
    assert payload["keywords"][0]["evidence"] == {
        "metric": "views_ceil", "unit": "approx_pageviews_upper_bound", "value": 1234,
        "provider_rank": 1, "top_list_censored": True,
    }
    assert payload["source_observations"][0]["keyword_id"] == payload["keywords"][0]["id"]
    assert not hasattr(app.state, "collection_service")


def test_local_wikimedia_fetch_rejects_out_of_window_and_extra_inputs_before_provider_call():
    app = create_local_workspace_app(settings=Settings.from_environment({"TREND_SCOUT_ENVIRONMENT": "test"}))
    app.state.wikimedia_adapter_factory = SyntheticWikimediaAdapter
    old_date = datetime.now(timezone.utc).date() - timedelta(days=8)
    with TestClient(app, base_url="http://localhost") as client:
        stale = client.post("/api/v1/stateless/sources/wikimedia/daily", json={
            "observation_date": old_date.isoformat(),
        })
        extra = client.post("/api/v1/stateless/sources/wikimedia/daily", json={
            "observation_date": (old_date + timedelta(days=7)).isoformat(), "url": "https://example.test",
        })

    assert stale.status_code == 422
    assert stale.json()["detail"]["code"] == "OBSERVATION_DATE_OUT_OF_RANGE"
    assert extra.status_code == 422


def test_wikimedia_source_fetch_route_is_not_exposed_outside_local_runtime():
    app = create_local_workspace_app(settings=Settings.from_environment({"TREND_SCOUT_ENVIRONMENT": "vercel"}))
    app.state.wikimedia_adapter_factory = lambda **_kwargs: (_ for _ in ()).throw(AssertionError("provider must not be called"))
    observation_date = datetime.now(timezone.utc).date() - timedelta(days=1)
    with TestClient(app, base_url="http://localhost") as client:
        response = client.post("/api/v1/stateless/sources/wikimedia/daily", json={
            "observation_date": observation_date.isoformat(),
        })
    assert response.status_code == 404
    assert response.json()["detail"]["code"] == "LOCAL_SOURCE_FETCH_ONLY"
