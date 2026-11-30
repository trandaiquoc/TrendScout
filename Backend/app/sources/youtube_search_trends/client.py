"""Strict request contract for YouTube-property Google Trends query discovery."""

from dataclasses import dataclass
from datetime import date

import httpx

from app.analysis.keyword_identity import normalize_keyword_text

DATAFORSEO_TRENDS_ENDPOINT = (
    "https://api.dataforseo.com/v3/keywords_data/google_trends/explore/live"
)
DATAFORSEO_PROVIDER_ID = "dataforseo_google_trends"
YOUTUBE_SEARCH_TRENDS_SOURCE_ID = "youtube_search_trends"
YOUTUBE_TRENDS_PARSER_VERSION = "dataforseo-youtube-trends-v1"
US_LOCATION_CODE = 2840
_ALLOWED_ITEM_TYPES = frozenset({"google_trends_queries_list", "google_trends_graph"})


@dataclass(frozen=True)
class YouTubeTrendsRequest:
    """One US YouTube Trends seed; query-list requests allow exactly one seed."""

    seed: str
    seed_keyword_id: str | None = None
    seed_source_id: str | None = None
    seed_origin: str = "SAVED_KEYWORD"
    start_date: date | None = None
    end_date: date | None = None
    item_types: tuple[str, ...] = (
        "google_trends_queries_list",
        "google_trends_graph",
    )

    def __post_init__(self):
        try:
            display, _ = normalize_keyword_text(self.seed)
        except (TypeError, ValueError):
            raise ValueError("one valid seed keyword is required") from None
        if (display != self.seed or len(display) > 100 or "," in display
                or any(char in display for char in '<>|"-+=~!:*()[]{}')):
            raise ValueError("seed contains unsupported DataForSEO query text")
        if (self.seed_keyword_id is not None
                and (not isinstance(self.seed_keyword_id, str)
                     or not self.seed_keyword_id.strip()
                     or len(self.seed_keyword_id) > 256)):
            raise ValueError("seed keyword ID is invalid")
        if (self.seed_source_id is not None
                and (not isinstance(self.seed_source_id, str)
                     or not self.seed_source_id.strip()
                     or len(self.seed_source_id) > 64
                     or not self.seed_source_id.replace("_", "").isalnum())):
            raise ValueError("seed source ID is invalid")
        if self.seed_origin not in {
                "SAVED_KEYWORD", "SAVED_NICHE", "SAVED_COLLECTION", "TAXONOMY"}:
            raise ValueError("unsupported seed origin")
        if ((self.start_date is None) != (self.end_date is None)
                or self.start_date is not None
                and (type(self.start_date) is not date
                     or type(self.end_date) is not date
                     or self.end_date < self.start_date
                     or self.start_date < date(2008, 1, 1))):
            raise ValueError("invalid YouTube Trends date range")
        if (not isinstance(self.item_types, tuple) or not self.item_types
                or not set(self.item_types) <= _ALLOWED_ITEM_TYPES
                or len(set(self.item_types)) != len(self.item_types)):
            raise ValueError("unsupported DataForSEO result types")


def build_request_payload(request: YouTubeTrendsRequest) -> list[dict]:
    if not isinstance(request, YouTubeTrendsRequest):
        raise ValueError("YouTube Trends request contract is required")
    task = {
        "keywords": [request.seed],
        "location_code": US_LOCATION_CODE,
        "language_code": "en",
        "type": "youtube",
        "item_types": list(request.item_types),
    }
    if request.start_date is not None:
        task["date_from"] = request.start_date.isoformat()
        task["date_to"] = request.end_date.isoformat()
    else:
        task["time_range"] = "past_12_months"
    return [task]


class DataForSEOYouTubeTrendsClient:
    """Authenticated HTTP transport; credentials are injected and never logged."""

    def __init__(self, *, client: httpx.AsyncClient, username: str, password: str):
        if (not isinstance(client, httpx.AsyncClient)
                or not isinstance(username, str) or not username.strip()
                or not isinstance(password, str) or not password):
            raise ValueError("HTTP client and DataForSEO Basic Auth credentials are required")
        self._client = client
        self._auth = httpx.BasicAuth(username, password)

    async def related_queries(self, request: YouTubeTrendsRequest) -> httpx.Response:
        """Fetch one documented query-list task with US and YouTube scope fixed."""
        return await self._client.post(
            DATAFORSEO_TRENDS_ENDPOINT,
            json=build_request_payload(request),
            auth=self._auth,
            headers={"Accept": "application/json"},
            timeout=httpx.Timeout(60.0, connect=5.0),
        )
