"""Versioned provider endpoints and capabilities; adapters remain source-specific."""

from dataclasses import dataclass

WIKIMEDIA_SOURCE_ID = "wikimedia_pageviews_top_per_country"
YOUTUBE_SOURCE_ID = "youtube_video_search"
YOUTUBE_SEARCH_TRENDS_SOURCE_ID = "youtube_search_trends"
GOOGLE_SOURCE_ID = "google_web_serp"
BING_SOURCE_ID = "bing_web_serp"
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


SOURCE_CAPABILITIES = (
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
        credential_reference="YOUTUBE_API_KEY",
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
        source_id=YOUTUBE_SEARCH_TRENDS_SOURCE_ID,
        display_name="YouTube Search Trends",
        icon="↗",
        provider_id="dataforseo_google_trends",
        capability_version=1,
        endpoint=(
            "https://api.dataforseo.com/v3/keywords_data/google_trends/explore/live"
        ),
        method="POST",
        readiness="IMPLEMENTED",
        default_enabled=False,
        adapter_status="OFFLINE_CONTRACT_VERIFIED",
        approval_status="OWNER_DEMO_AUTHORIZED",
        configuration_status="SERVER_SIDE_CREDENTIALS_REQUIRED",
        live_verification_status="NOT_VERIFIED",
        local_live_verification_status="NOT_VERIFIED",
        production_readiness="NOT_CONFIGURED",
        supported_data_modes=("LIVE",),
        known_limitations=(
            "Seeded related-query discovery; this provider does not return a seedless US query feed.",
            "Google Trends relative interest is not absolute search volume or purchase intent.",
            "US country scope does not establish searcher residence or population demand.",
            "Top and rising query lists are provider aggregates, not TrendScout growth calculations.",
            "Provider access and upstream Google terms remain subject to account configuration and rights.",
        ),
        credential_reference="DATAFORSEO_LOGIN,DATAFORSEO_PASSWORD",
        market="Google Trends country scope US; not searcher residence",
        language="en provider language scope",
        query_based=True,
        metric_name="google_trends_relative_interest",
        metric_unit="relative index 0-100",
        metric_description=(
            "Google Trends relative popularity for related YouTube Search queries; "
            "the separate rising value is provider-reported"
        ),
        capabilities=("related_query_discovery", "relative_interest", "rising_queries"),
        keyword_extraction_modes=("DIRECT_KEYWORD",),
        platform_id="youtube_search",
        evidence_roles=("TREND_SIGNAL",),
        independence_domain="dataforseo_google_trends_youtube_search",
    ),
    SourceCapability(
        source_id=GOOGLE_SOURCE_ID,
        display_name="Google Search",
        icon="G",
        provider_id="serpapi_google",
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
        supported_data_modes=("SYNTHETIC",),
        known_limitations=(
            "Offline mock transport only; live execution is not configured or enabled.",
            "SERP position is not search volume or purchase demand.",
            "Provider, terms, retention, and cost require approval.",
        ),
        credential_reference="SERPAPI_API_KEY",
        market="Google gl=us localization filter; not author or viewer residence",
        language="Google hl=en interface/results filter",
        query_based=True,
        metric_name="result_rank",
        metric_unit="ordinal result position",
        metric_description="Position in the returned Google SERP sample",
        capabilities=("query_search", "offset_pagination", "provider_sample"),
        # Google Trends supplies an explicit canonical_keyword; SERP titles and
        # snippets remain ineligible for extraction.
        keyword_extraction_modes=("DIRECT_KEYWORD",),
        platform_id="google_search",
        evidence_roles=("VERIFICATION",),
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
        supported_data_modes=("SYNTHETIC",),
        known_limitations=(
            "Offline mock transport only; live execution is not configured or enabled.",
            "SERP position is not search volume or purchase demand.",
            "Provider, terms, retention, and cost require approval.",
        ),
        credential_reference="SERPAPI_API_KEY",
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

_BY_SOURCE_ID = {item.source_id: item for item in SOURCE_CAPABILITIES}


def source_capability(source_id: str) -> SourceCapability:
    """Return a public capability without implying an adapter is available."""
    try:
        return _BY_SOURCE_ID[source_id]
    except KeyError:
        raise ValueError(f"Unsupported source capability: {source_id}") from None
