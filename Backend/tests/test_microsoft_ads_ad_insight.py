import asyncio
import json
from datetime import datetime, timezone

import httpx
import pytest

from app.sources.microsoft_ads.ad_insight import (
    KEYWORD_IDEAS_URL,
    NETWORK,
    OAUTH_SCOPE,
    SOURCE_ID,
    TOKEN_URL,
    MicrosoftAdsAdInsightAdapter,
    MicrosoftAdsConfig,
    MicrosoftAdsError,
    build_request,
    normalize_ideas,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def config():
    return MicrosoftAdsConfig(
        client_id="client-id",
        client_secret="client-secret",
        refresh_token="refresh-token",
        developer_token="developer-token",
        customer_id="12345",
        account_id="67890",
        us_location_id=1,
    )


def idea(keyword="portable espresso maker", counts=None):
    return {
        "Keyword": keyword,
        "MonthlySearchCounts": counts if counts is not None else list(range(12)),
        "Competition": "Low",
    }


def test_config_requires_all_seven_minimum_values_without_exposing_them():
    with pytest.raises(MicrosoftAdsError) as error:
        MicrosoftAdsConfig.from_environment({})
    assert error.value.code == "MICROSOFT_ADS_CREDENTIALS_MISSING"
    assert "refresh-token" not in str(error.value)


def test_build_request_is_one_bounded_us_english_owned_network_monthly_batch():
    request = build_request(
        ["portable espresso maker", "travel kettle"], location_id=2840, now=NOW
    )
    assert request["ExpandIdeas"] is True
    assert request["IdeaAttributes"] == ["Keyword", "MonthlySearchCounts", "Competition"]
    parameters = {item["Type"]: item for item in request["SearchParameters"]}
    assert parameters["QuerySearchParameter"]["Queries"] == [
        "portable espresso maker", "travel kettle"
    ]
    assert parameters["LocationSearchParameter"]["Locations"] == [{"LocationId": 2840}]
    assert parameters["LanguageSearchParameter"]["Languages"] == [{"Language": "English"}]
    assert parameters["NetworkSearchParameter"]["Network"]["Network"] == NETWORK
    date_range = parameters["DateRangeSearchParameter"]
    assert date_range["StartDate"] == {"Day": 1, "Month": 12, "Year": 2025}
    assert date_range["EndDate"] == {"Day": 30, "Month": 11, "Year": 2026}


def test_normalize_dates_counts_and_zero_without_synthesizing_missing_months():
    counts = ["0", *range(1, 12)]
    records, rejected = normalize_ideas(
        {"KeywordIdeas": [idea(counts=counts)]},
        fetched_at=NOW, seeds=[" portable espresso maker "], now=NOW,
    )
    assert rejected == 0
    assert len(records) == 1
    record = records[0]
    assert record["source"] == SOURCE_ID
    assert record["metric_unit"] == "searches_per_month"
    assert record["metric_value"] == 0
    assert record["monthly_observations"][0] == {
        "observation_month": "2026-11-01", "value": 0,
    }
    assert record["monthly_observations"][-1] == {
        "observation_month": "2025-12-01", "value": 11,
    }
    assert "INSUFFICIENT_MONTHLY_HISTORY" not in record.get("quality_flags", [])


def test_normalize_marks_short_history_partial_and_rejects_invalid_counts():
    records, rejected = normalize_ideas(
        {"KeywordIdeas": [idea(counts=[10, 8, 6]), idea("bad metric", [1, None, 2])]},
        fetched_at=NOW, seeds=["portable espresso maker"], now=NOW,
    )
    assert rejected == 1
    assert records[0]["quality_flags"] == ["INSUFFICIENT_MONTHLY_HISTORY"]
    assert len(records[0]["monthly_observations"]) == 3


def test_normalize_deduplicates_identical_ideas_and_rejects_conflicting_duplicates():
    same = idea(counts=list(range(12)))
    records, rejected = normalize_ideas(
        {"KeywordIdeas": [same, idea(keyword="PORTABLE ESPRESSO MAKER", counts=list(range(12)))]},
        fetched_at=NOW, seeds=["portable espresso maker"], now=NOW,
    )
    assert rejected == 0
    assert len(records) == 1
    assert records[0]["duplicate_idea_count"] == 2

    conflict = normalize_ideas(
        {"KeywordIdeas": [same, idea(keyword="PORTABLE ESPRESSO MAKER", counts=[20] * 12), same]},
        fetched_at=NOW, seeds=["portable espresso maker"], now=NOW,
    )
    assert conflict == ([], 3)


def test_live_adapter_uses_oauth_then_one_provider_batch_and_safe_scope():
    seen = []

    def handle(request):
        seen.append(request)
        if request.url == httpx.URL(TOKEN_URL):
            assert request.headers["content-type"] == "application/x-www-form-urlencoded"
            assert httpx.QueryParams(request.content.decode())["scope"] == OAUTH_SCOPE
            return httpx.Response(200, json={"access_token": "access-token"})
        assert str(request.url) == KEYWORD_IDEAS_URL
        assert request.headers["authorization"] == "Bearer access-token"
        assert request.headers["customerid"] == "12345"
        assert request.headers["customeraccountid"] == "67890"
        assert request.headers["developertoken"] == "developer-token"
        body = json.loads(request.content)
        assert body["SearchParameters"][0]["Queries"] == ["portable espresso maker"]
        return httpx.Response(200, json={"KeywordIdeas": [idea()]}, headers={"TrackingId": "track-1"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    adapter = MicrosoftAdsAdInsightAdapter(config(), client=client, clock=lambda: NOW)
    result = asyncio.run(adapter.fetch(["portable espresso maker"]))
    asyncio.run(client.aclose())
    assert result["status"] == "SUCCESS"
    assert result["record_count"] == 1
    assert result["provider_request_count"] == 1
    assert result["coverage"]["http_request_count"] == 2
    assert result["coverage"]["provider_tracking_id"] == "track-1"
    assert len(seen) == 2


def test_oauth_failure_stops_before_the_search_request_and_does_not_leak_response():
    seen = []

    def handle(request):
        seen.append(request.url)
        return httpx.Response(401, json={"error_description": "sensitive-provider-detail"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    adapter = MicrosoftAdsAdInsightAdapter(config(), client=client, clock=lambda: NOW)
    with pytest.raises(MicrosoftAdsError) as error:
        asyncio.run(adapter.fetch(["portable espresso maker"]))
    asyncio.run(client.aclose())
    assert error.value.code == "MICROSOFT_ADS_OAUTH_FAILED"
    assert "sensitive-provider-detail" not in str(error.value)
    assert seen == [httpx.URL(TOKEN_URL)]


def test_empty_provider_response_is_failure_not_zero_volume_success():
    def handle(request):
        if request.url == httpx.URL(TOKEN_URL):
            return httpx.Response(200, json={"access_token": "access-token"})
        return httpx.Response(200, json={"KeywordIdeas": []})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    adapter = MicrosoftAdsAdInsightAdapter(config(), client=client, clock=lambda: NOW)
    result = asyncio.run(adapter.fetch(["portable espresso maker"]))
    asyncio.run(client.aclose())
    assert result["status"] == "FAILED"
    assert result["record_count"] == 0
    assert result["error_code"] == "MICROSOFT_ADS_NO_VALID_RECORDS"
    assert result["records"] == []
