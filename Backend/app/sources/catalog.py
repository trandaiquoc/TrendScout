"""Versioned provider endpoints and capabilities; adapters remain source-specific."""

from dataclasses import dataclass, replace

WIKIMEDIA_SOURCE_ID = "wikimedia_pageviews_top_per_country"
YOUTUBE_SOURCE_ID = "youtube_video_search"
LEGACY_GOOGLE_SERP_SOURCE_ID = "google_web_serp"
# Fresh provider observations use a source identity that describes the bulk
# Trends contract. Keep the former ID only for historical stored rows.
GOOGLE_SOURCE_ID = "google_trends_bulk"
BING_SOURCE_ID = "bing_web_serp"
MICROSOFT_ADS_SOURCE_ID = "microsoft_advertising_search_network"
YOUTUBE_TRENDS_SOURCE_ID = "google_trends_youtube_search"
WIKIMEDIA_CONTEXT_SOURCE_ID = "wikimedia_entity_context"

DEFAULT_WIKIMEDIA_USER_AGENT = "TrendScout/0.1 (https://github.com/trandaiquoc/TrendScout)"


@dataclass(frozen=True)
class SourceCapability:
    source_id: str
    display_name: str
    icon: str
    provider_id: str
    capability_version: int
    endpoint: str
    method: str
    readiness: str
    default_enabled: bool
    adapter_status: str
    approval_status: str
    configuration_status: str
    live_verification_status: str
    local_live_verification_status: str
    production_readiness: str
    supported_data_modes: tuple[str, ...]
    known_limitations: tuple[str, ...]
    credential_reference: str | None
    market: str
    language: str | None
    query_based: bool
    metric_name: str
    metric_unit: str
    metric_description: str
    capabilities: tuple[str, ...]
    keyword_extraction_modes: tuple[str, ...] = ()
    platform_id: str = "unknown"
    evidence_roles: tuple[str, ...] = ()
    independence_domain: str | None = None
    policy_restricted_roles: tuple[str, ...] = ()


_SOURCE_CATALOG = (
    SourceCapability(
        source_id=WIKIMEDIA_SOURCE_ID,
        display_name="Wikimedia Pageviews",
        icon="W",
        provider_id="wikimedia_aqs",
        capability_version=1,
        endpoint=(
            "https://wikimedia.org/api/rest_v1/metrics/pageviews/top-per-country/US/all-access"
        ),
        method="GET",
        readiness="IMPLEMENTED",
        default_enabled=True,
        adapter_status="IMPLEMENTED",
        approval_status="PENDING_LIVE_APPROVAL",
        configuration_status="NOT_REQUIRED",
        live_verification_status="LOCAL_LIVE_VERIFIED",
        local_live_verification_status="LOCAL_LIVE_VERIFIED",
        production_readiness="NOT_PRODUCTION_READY",
        supported_data_modes=("SYNTHETIC", "LIVE"),
        known_limitations=(
            "Top-list membership is censored; absence is not zero.",
            "Approximate pageviews do not measure unique audience or purchase intent.",
            "Local LIVE was verified historically; current runtime health is reported separately.",
        ),
        credential_reference=None,
        market="US country-scoped Wikimedia top list",
        language=None,
        query_based=False,
        metric_name="views_ceil",
        metric_unit="approx_pageviews_upper_bound",
        metric_description="Approximate upper-bound pageviews for listed pages",
        capabilities=(
            "daily_snapshot",
            "latest_available",
            "seven_day_history",
            "top_list_censored",
        ),
        keyword_extraction_modes=("DIRECT_KEYWORD",),
        platform_id="wikimedia",
        evidence_roles=("TREND_SIGNAL",),
        independence_domain="wikimedia_pageviews",
    ),
    SourceCapability(
        source_id=YOUTUBE_SOURCE_ID,
        display_name="YouTube",
        icon="▶",
        provider_id="youtube_data_api_v3",
        capability_version=1,
        endpoint="https://www.googleapis.com/youtube/v3/search",
        method="GET",
        readiness="IMPLEMENTED",
        default_enabled=False,
        adapter_status="IMPLEMENTED_OFFLINE_VERIFIED",
        approval_status="PENDING_APPROVAL",
        configuration_status="SERVER_SIDE_OPTIONAL",
        live_verification_status="NOT_VERIFIED",
        local_live_verification_status="NOT_VERIFIED",
        production_readiness="NOT_APPROVED",
        supported_data_modes=("LIVE",),
        known_limitations=(
            "Live requests require owner approval, a server-side key, and the designated host; this runtime permits only owner-triggered local fetches.",
            "Search rank is not view count, search volume, trending rank, or product demand.",
            "TrendScout keyword extraction and derived metrics remain disabled; search results are source evidence only.",
            "US regionCode indicates viewability, not the residence of viewers or creators.",
        ),
        credential_reference=None,
        market="US regionCode filter; not author or viewer residence",
        language="en relevance filter",
        query_based=True,
        metric_name="result_rank",
        metric_unit="ordinal result position",
        metric_description="Position in query-scoped YouTube search results",
        capabilities=("query_search", "next_page_token", "region_filter", "language_filter"),
        keyword_extraction_modes=(),
        platform_id="youtube",
        evidence_roles=("VIDEO_EVIDENCE_ONLY",),
        independence_domain="youtube_data_api_search",
        policy_restricted_roles=("VIDEO_EVIDENCE_ONLY",),
    ),
    SourceCapability(
        source_id=GOOGLE_SOURCE_ID,
        display_name="Google Trends",
        icon="G",
        provider_id="google_trends_public_bigquery",
        capability_version=2,
        endpoint="https://bigquery.googleapis.com/bigquery/v2/projects/{project}/queries",
        method="POST",
        readiness="IMPLEMENTED",
        default_enabled=True,
        adapter_status="IMPLEMENTED",
        approval_status="PENDING_LIVE_ACCEPTANCE",
        configuration_status="SERVER_SIDE_REQUIRED",
        live_verification_status="NOT_VERIFIED",
        local_live_verification_status="LOCAL_LIVE_VERIFIED",
        production_readiness="NOT_APPROVED",
        supported_data_modes=("LIVE",),
        known_limitations=(
            "BigQuery scores are relative interest indexes, not search volume or purchase intent.",
            "Top and rising terms are censored per DMA; absence is not zero.",
            "RSS is a limited current feed and has separate provider freshness.",
            "DMA coverage and historical weeks vary by term; insufficient baselines stay unclassified.",
        ),
        credential_reference="GOOGLE_BIGQUERY_CREDENTIALS_BASE64",
        market="US DMA-scoped Google Trends signals; not proof of purchase demand",
        language="en filter where provider supplies language",
        query_based=False,
        metric_name="relative_search_interest",
        metric_unit="index_0_100",
        metric_description="Provider relative interest index, kept separate from rank, growth and RSS traffic buckets",
        capabilities=("bulk_snapshot", "weekly_history", "top_terms", "rising_terms", "dma_coverage", "limited_rss_feed"),
        keyword_extraction_modes=("DIRECT_KEYWORD",),
        platform_id="google_trends",
        evidence_roles=("TREND_SIGNAL",),
    ),
    SourceCapability(
        source_id=MICROSOFT_ADS_SOURCE_ID,
        display_name="Microsoft Advertising Search Network",
        icon="M",
        provider_id="microsoft_ads_ad_insight",
        capability_version=1,
        endpoint=(
            "https://adinsight.api.bingads.microsoft.com/AdInsight/v13/KeywordIdeas/Query"
        ),
        method="POST",
        readiness="BLOCKED_EXTERNAL",
        default_enabled=False,
        adapter_status="IMPLEMENTED_OFFLINE_VERIFIED",
        approval_status="BLOCKED_EXTERNAL",
        configuration_status="NOT_CONFIGURED",
        live_verification_status="NOT_VERIFIED",
        local_live_verification_status="OFFLINE_CONTRACT_VERIFIED",
        production_readiness="NOT_READY",
        supported_data_modes=("LIVE",),
        known_limitations=(
            "Seed-based keyword discovery only; this is not a global Bing Top/Rising feed.",
            "Search counts are monthly absolute volume, not daily data or Google relative interest.",
            "OwnedAndOperatedOnly covers Microsoft-owned properties and selected traffic, not Bing alone.",
            "A permissioned Microsoft Advertising account and OAuth/developer credentials are required.",
            "Provider API quota and billing conditions have not been verified for an existing account.",
        ),
        credential_reference=(
            "MICROSOFT_ADS_OAUTH_CLIENT_ID, MICROSOFT_ADS_OAUTH_CLIENT_SECRET, "
            "MICROSOFT_ADS_REFRESH_TOKEN, MICROSOFT_ADS_DEVELOPER_TOKEN, "
            "MICROSOFT_ADS_CUSTOMER_ID, MICROSOFT_ADS_ACCOUNT_ID, "
            "MICROSOFT_ADS_US_LOCATION_ID"
        ),
        market="US location filter; Microsoft owned-and-operated search network, not Bing-only",
        language="English filter",
        query_based=True,
        metric_name="monthly_search_count",
        metric_unit="searches_per_month",
        metric_description=(
            "Provider-reported absolute monthly search count for seed-derived keyword ideas"
        ),
        capabilities=(
            "bounded_seed_batch",
            "historical_monthly_search_counts",
            "us_location_filter",
            "english_language_filter",
            "microsoft_owned_and_operated_network",
        ),
        keyword_extraction_modes=("DIRECT_KEYWORD",),
        platform_id="microsoft_advertising_search_network",
        evidence_roles=("TREND_SIGNAL",),
    ),
    SourceCapability(
        source_id=YOUTUBE_TRENDS_SOURCE_ID,
        display_name="YouTube Search (Google Trends)",
        icon="▶",
        provider_id="google_trends_explore_csv",
        capability_version=1,
        endpoint="https://trends.google.com/trends/explore",
        method="IMPORT",
        readiness="PARTIAL",
        default_enabled=False,
        adapter_status="OFFICIAL_CSV_IMPORT",
        approval_status="PENDING_AUTOMATED_SOURCE_VERIFICATION",
        configuration_status="MANUAL_IMPORT",
        live_verification_status="IMPORT_ONLY",
        local_live_verification_status="OFFICIAL_EXPORT_VERIFIED",
        production_readiness="NOT_READY",
        supported_data_modes=("LIVE",),
        known_limitations=(
            "CSV imports are user-triggered imports, never automatic LIVE Fetches.",
            "Google Trends Explore's CSV does not embed property, geography, or observation dates; these are declared at import.",
            "Explore does not filter query language; English cannot be asserted from US geography or interface language.",
            "Top relative interest and Rising provider growth are separate metrics; neither is absolute search volume.",
            "A single imported period has no historical baseline; computed trend state remains insufficient.",
            "Google Trends API Alpha access and YouTube Search property support remain unverified.",
        ),
        credential_reference=None,
        market="United States geography selected in Google Trends Explore; not proof of US users or audience",
        language="Unfiltered by provider; imported query language is unknown",
        query_based=False,
        metric_name="relative_search_interest",
        metric_unit="index_0_100",
        metric_description=(
            "Provider relative search interest for Top rows; Rising growth percentage and Breakout are stored separately"
        ),
        capabilities=("official_csv_import", "top_queries", "rising_queries", "breakout_indicator"),
        keyword_extraction_modes=("DIRECT_KEYWORD",),
        platform_id="youtube_search",
        evidence_roles=("TREND_SIGNAL",),
        independence_domain="google_trends_youtube_search",
    ),
    SourceCapability(
        source_id=BING_SOURCE_ID,
        display_name="Bing Search",
        icon="B",
        provider_id="serpapi_bing",
        capability_version=1,
        endpoint="https://serpapi.com/search.json",
        method="GET",
        readiness="PENDING_APPROVAL",
        default_enabled=False,
        adapter_status="IMPLEMENTED_OFFLINE_VERIFIED",
        approval_status="PENDING_APPROVAL",
        configuration_status="NOT_CONFIGURED",
        live_verification_status="NOT_VERIFIED",
        local_live_verification_status="NOT_VERIFIED",
        production_readiness="NOT_APPROVED",
        supported_data_modes=("SYNTHETIC", "LIVE"),
        known_limitations=(
            "Offline mock transport only; live execution is not configured or enabled.",
            "SERP position is not search volume or purchase demand.",
            "Provider, terms, retention, and cost require approval.",
        ),
        credential_reference=None,
        market="Bing mkt=en-US localization filter; not author or viewer residence",
        language="en-US localization filter",
        query_based=True,
        metric_name="result_rank",
        metric_unit="ordinal result position",
        metric_description="Position in the returned Bing SERP sample",
        capabilities=("query_search", "offset_pagination", "provider_sample"),
        keyword_extraction_modes=(),
        platform_id="bing_search",
        evidence_roles=("VERIFICATION",),
        independence_domain="serpapi_search_verification",
    ),
)

MANUAL_IMPORT_SOURCE_CAPABILITIES = tuple(
    item for item in _SOURCE_CATALOG if item.method == "IMPORT"
)

SOURCE_CAPABILITIES = tuple(
    item for item in _SOURCE_CATALOG
    if item.source_id in {
        WIKIMEDIA_SOURCE_ID, GOOGLE_SOURCE_ID, MICROSOFT_ADS_SOURCE_ID,
    }
)

_RETIRED_SOURCE_IDS = {LEGACY_GOOGLE_SERP_SOURCE_ID, BING_SOURCE_ID, YOUTUBE_SOURCE_ID}
_HISTORICAL_SOURCE_CAPABILITIES = tuple(
    replace(
        item,
        readiness="RETIRED",
        default_enabled=False,
        adapter_status="RETIRED",
        approval_status="RETIRED",
        configuration_status="NOT_SUPPORTED",
        live_verification_status="NOT_VERIFIED",
        local_live_verification_status="NOT_VERIFIED",
        production_readiness="NOT_APPROVED",
        supported_data_modes=(),
        known_limitations=(
            "Legacy provider adapter is retired; this descriptor is retained only to read "
            "historical source records.",
            *item.known_limitations,
        ),
        credential_reference=None,
    )
    for item in _SOURCE_CATALOG if item.source_id in _RETIRED_SOURCE_IDS
) + (replace(
    next(item for item in _SOURCE_CATALOG if item.source_id == GOOGLE_SOURCE_ID),
    source_id=LEGACY_GOOGLE_SERP_SOURCE_ID,
    display_name="Google Search (historical SERP)",
    provider_id="serpapi_google_legacy",
    readiness="RETIRED",
    default_enabled=False,
    adapter_status="RETIRED",
    approval_status="RETIRED",
    configuration_status="NOT_SUPPORTED",
    live_verification_status="NOT_VERIFIED",
    local_live_verification_status="NOT_VERIFIED",
    production_readiness="NOT_APPROVED",
    endpoint="https://serpapi.com/search.json",
    supported_data_modes=(),
    known_limitations=("Legacy SERP records are historical evidence only.",),
    credential_reference=None,
    metric_name="result_rank",
    metric_unit="ordinal result position",
    metric_description="Position in the legacy Google SERP sample",
    capabilities=("historical_records_only",),
    keyword_extraction_modes=(),
    platform_id="google_search_legacy",
    evidence_roles=("HISTORICAL_ONLY",),
),)
_BY_SOURCE_ID = {
    item.source_id: item
    for item in (
        *SOURCE_CAPABILITIES,
        *MANUAL_IMPORT_SOURCE_CAPABILITIES,
        *_HISTORICAL_SOURCE_CAPABILITIES,
    )
}


def source_capability(source_id: str) -> SourceCapability:
    """Return a public capability without implying an adapter is available."""
    try:
        return _BY_SOURCE_ID[source_id]
    except KeyError:
        raise ValueError(f"Unsupported source capability: {source_id}") from None
