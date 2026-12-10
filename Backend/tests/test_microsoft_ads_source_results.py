from datetime import datetime, timezone

from app.discovery.source_results import _observation
from app.retention.source_policy import source_retention_policy
from app.sources.ai_transfer_policy import ai_transfer_policy, public_input_fields
from app.sources.catalog import MICROSOFT_ADS_SOURCE_ID, source_capability
from app.sources.microsoft_ads.ad_insight import normalize_ideas

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def record():
    records, rejected = normalize_ideas(
        {"KeywordIdeas": [{"Keyword": "portable espresso maker",
                           "MonthlySearchCounts": list(range(12))}]},
        fetched_at=NOW,
        seeds=["portable espresso maker"],
        now=NOW,
    )
    assert rejected == 0
    return records[0]


def test_source_catalog_keeps_microsoft_monthly_search_metric_distinct():
    capability = source_capability(MICROSOFT_ADS_SOURCE_ID)
    assert capability.metric_name == "monthly_search_count"
    assert capability.metric_unit == "searches_per_month"
    assert capability.default_enabled is False
    assert capability.platform_id == "microsoft_advertising_search_network"


def test_source_result_preserves_us_network_and_monthly_provenance():
    item = record()
    observations = _observation(
        MICROSOFT_ADS_SOURCE_ID,
        item,
        {"data_mode": "LIVE", "status": "SUCCESS"},
    )
    assert len(observations) == 1
    result = observations[0]
    assert result.market_evidence == "US_FILTER_ONLY"
    assert result.language == "en"
    assert result.source_metric_name == "monthly_search_count"
    assert result.source_metric_unit == "searches_per_month"
    assert result.source_metric_value == 0
    assert result.source_metrics["network_scope"] == "OwnedAndOperatedOnly"
    assert len(result.source_metrics["monthly_observations"]) == 12


def test_incompatible_network_and_incomplete_provenance_are_rejected():
    source = record()
    bad_network = {**source, "network_scope": "OwnedAndOperatedAndSyndicatedSearch"}
    bad_month = {**source, "monthly_observations": [
        *source["monthly_observations"][:4], *source["monthly_observations"][5:]
    ]}
    source_result = {"data_mode": "LIVE", "status": "SUCCESS"}
    assert _observation(MICROSOFT_ADS_SOURCE_ID, bad_network, source_result) == ()
    assert _observation(MICROSOFT_ADS_SOURCE_ID, bad_month, source_result) == ()


def test_retention_remains_seven_day_and_ai_transfer_fails_closed():
    policy = source_retention_policy(MICROSOFT_ADS_SOURCE_ID)
    assert policy.review_status == "partial"
    assert ai_transfer_policy(MICROSOFT_ADS_SOURCE_ID) is None
    assert public_input_fields([MICROSOFT_ADS_SOURCE_ID], task="classification") == frozenset()
