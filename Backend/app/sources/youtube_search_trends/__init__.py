"""YouTube Search interest through the documented DataForSEO Google Trends API."""

from app.sources.youtube_search_trends.client import (
    DataForSEOYouTubeTrendsClient,
    YouTubeTrendsRequest,
    build_request_payload,
)
from app.sources.youtube_search_trends.models import (
    YouTubeRelatedQuery,
    YouTubeTrendsResult,
    parse_related_query_response,
)

__all__ = [
    "DataForSEOYouTubeTrendsClient",
    "YouTubeRelatedQuery",
    "YouTubeTrendsRequest",
    "YouTubeTrendsResult",
    "build_request_payload",
    "parse_related_query_response",
]
