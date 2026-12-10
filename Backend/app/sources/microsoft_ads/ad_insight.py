"""Bounded Microsoft Advertising Ad Insight keyword demand adapter.

This source reports seed-based monthly search counts for the Microsoft
Advertising Search Network. It is not a global Bing Top/Rising feed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any

import httpx

SOURCE_ID = "microsoft_advertising_search_network"
PROVIDER_ID = "microsoft_ads_ad_insight"
TRANSPORT_ID = "get_keyword_ideas_rest_v13"
NETWORK = "OwnedAndOperatedOnly"
TOKEN_URL = "https://login.microsoftonline.com/common/oauth2/v2.0/token"
KEYWORD_IDEAS_URL = "https://adinsight.api.bingads.microsoft.com/AdInsight/v13/KeywordIdeas/Query"
OAUTH_SCOPE = "https://ads.microsoft.com/msads.manage offline_access"
MAX_SEEDS = 50
MAX_IDEAS = 3000
HISTORY_MONTHS = 12


class MicrosoftAdsError(RuntimeError):
    """Safe, non-secret provider or configuration failure."""

    def __init__(self, code: str, *, status: int | None = None):
        if not isinstance(code, str) or not re.fullmatch(r"MICROSOFT_ADS_[A-Z0-9_]{1,64}", code):
            code = "MICROSOFT_ADS_PROVIDER_ERROR"
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class MicrosoftAdsConfig:
    client_id: str
    client_secret: str
    refresh_token: str
    developer_token: str
    customer_id: str
    account_id: str
    us_location_id: int

    @classmethod
    def from_environment(cls, environment: dict[str, str]) -> "MicrosoftAdsConfig":
        names = (
            "MICROSOFT_ADS_OAUTH_CLIENT_ID",
            "MICROSOFT_ADS_OAUTH_CLIENT_SECRET",
            "MICROSOFT_ADS_REFRESH_TOKEN",
            "MICROSOFT_ADS_DEVELOPER_TOKEN",
            "MICROSOFT_ADS_CUSTOMER_ID",
            "MICROSOFT_ADS_ACCOUNT_ID",
            "MICROSOFT_ADS_US_LOCATION_ID",
        )
        if not isinstance(environment, dict):
            raise MicrosoftAdsError("MICROSOFT_ADS_CONFIG_INVALID")
        values = {name: environment.get(name) for name in names}
        if any(not isinstance(value, str) or not value.strip() for value in values.values()):
            raise MicrosoftAdsError("MICROSOFT_ADS_CREDENTIALS_MISSING")
        location_text = values["MICROSOFT_ADS_US_LOCATION_ID"].strip()
        if not location_text.isdecimal() or int(location_text) < 1:
            raise MicrosoftAdsError("MICROSOFT_ADS_LOCATION_CONFIG_INVALID")
        for name in names[:-1]:
            if len(values[name]) > 8192:
                raise MicrosoftAdsError("MICROSOFT_ADS_CONFIG_INVALID")
        for name in ("MICROSOFT_ADS_CUSTOMER_ID", "MICROSOFT_ADS_ACCOUNT_ID"):
            if not values[name].strip().isdecimal():
                raise MicrosoftAdsError("MICROSOFT_ADS_ACCOUNT_CONFIG_INVALID")
        return cls(
            client_id=values[names[0]].strip(),
            client_secret=values[names[1]],
            refresh_token=values[names[2]],
            developer_token=values[names[3]].strip(),
            customer_id=values[names[4]].strip(),
            account_id=values[names[5]].strip(),
            us_location_id=int(location_text),
        )


def _month_shift(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _month_bounds(now: datetime) -> tuple[date, date]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise MicrosoftAdsError("MICROSOFT_ADS_CLOCK_INVALID")
    utc_now = now.astimezone(timezone.utc)
    current_month = date(utc_now.year, utc_now.month, 1)
    end = _month_shift(current_month, -1)
    return _month_shift(end, -(HISTORY_MONTHS - 1)), _end_of_month(end)


def _end_of_month(day: date) -> date:
    following = _month_shift(day, 1)
    return date.fromordinal(following.toordinal() - 1)


def build_request(seeds: list[str], *, location_id: int, now: datetime) -> dict[str, Any]:
    """Build one US English batch for the latest 12 completed months."""
    if not isinstance(seeds, list) or not seeds or len(seeds) > MAX_SEEDS:
        raise MicrosoftAdsError("MICROSOFT_ADS_SEED_BATCH_INVALID")
    normalized = []
    for seed in seeds:
        if not isinstance(seed, str) or not seed.strip() or len(seed.strip()) > 100:
            raise MicrosoftAdsError("MICROSOFT_ADS_SEED_INVALID")
        normalized.append(" ".join(seed.split()))
    if len({item.casefold() for item in normalized}) != len(normalized):
        normalized = list(dict.fromkeys(item.casefold() for item in normalized))
        normalized = [next(seed for seed in seeds if " ".join(seed.split()).casefold() == item)
                      for item in normalized]
    if type(location_id) is not int or location_id < 1:
        raise MicrosoftAdsError("MICROSOFT_ADS_LOCATION_CONFIG_INVALID")
    start, end = _month_bounds(now)
    return {
        "ExpandIdeas": True,
        "IdeaAttributes": ["Keyword", "MonthlySearchCounts", "Competition"],
        "SearchParameters": [
            {"Type": "QuerySearchParameter", "Queries": normalized},
            {"Type": "LocationSearchParameter", "Locations": [{"LocationId": location_id}]},
            {"Type": "LanguageSearchParameter", "Languages": [{"Language": "English"}]},
            {"Type": "NetworkSearchParameter", "Network": {"Network": NETWORK}},
            {"Type": "DateRangeSearchParameter",
             "StartDate": {"Day": start.day, "Month": start.month, "Year": start.year},
             "EndDate": {"Day": end.day, "Month": end.month, "Year": end.year}},
        ],
    }


def normalize_ideas(payload: dict[str, Any], *, fetched_at: datetime,
                    seeds: list[str], now: datetime) -> tuple[list[dict[str, Any]], int]:
    """Convert provider ideas into bounded, dated monthly observations."""
    if fetched_at.tzinfo is None or fetched_at.utcoffset() is None:
        raise MicrosoftAdsError("MICROSOFT_ADS_FETCH_TIME_INVALID")
    if not isinstance(payload, dict) or not isinstance(payload.get("KeywordIdeas"), list):
        raise MicrosoftAdsError("MICROSOFT_ADS_RESPONSE_INVALID")
    ideas = payload["KeywordIdeas"]
    if len(ideas) > MAX_IDEAS:
        raise MicrosoftAdsError("MICROSOFT_ADS_RESPONSE_LIMIT_EXCEEDED")
    utc_now = now.astimezone(timezone.utc)
    end_month = _month_shift(date(utc_now.year, utc_now.month, 1), -1)
    request_seeds = tuple(dict.fromkeys(" ".join(seed.split()) for seed in seeds))
    records: dict[str, dict[str, Any]] = {}
    conflicted: set[str] = set()
    rejected = 0
    for idea in ideas:
        if not isinstance(idea, dict):
            rejected += 1
            continue
        keyword = idea.get("Keyword")
        counts = idea.get("MonthlySearchCounts")
        if (not isinstance(keyword, str) or not keyword.strip() or len(keyword.strip()) > 256
                or not isinstance(counts, list) or not 1 <= len(counts) <= HISTORY_MONTHS):
            rejected += 1
            continue
        parsed_counts = []
        for count in counts:
            if type(count) is int and count >= 0:
                parsed_counts.append(count)
            elif isinstance(count, str) and count.isdecimal():
                parsed_counts.append(int(count))
            else:
                break
        if len(parsed_counts) != len(counts):
            rejected += 1
            continue
        keyword = " ".join(keyword.split())
        observations = []
        for offset, count in enumerate(parsed_counts):
            month = _month_shift(end_month, -offset)
            observations.append({"observation_month": month.isoformat(), "value": count})
        key = keyword.casefold()
        digest = hashlib.sha256(
            f"{SOURCE_ID}:{NETWORK}:{key}".encode("utf-8")
        ).hexdigest()
        candidate = {
            "source": SOURCE_ID,
            "provider_id": PROVIDER_ID,
            "transport_id": TRANSPORT_ID,
            "data_source": "MICROSOFT_ADS_AD_INSIGHT",
            "canonical_keyword": keyword,
            "source_record_id": digest,
            "keyword_extraction_mode": "DIRECT_KEYWORD",
            "raw_source_keyword": keyword,
            "country_scope": "US",
            "language_filter": "English",
            "market_evidence": "US_FILTER_ONLY",
            "network_scope": NETWORK,
            "metric_name": "monthly_search_count",
            "metric_unit": "searches_per_month",
            "metric_value": observations[0]["value"],
            "observation_month": observations[0]["observation_month"],
            "observed_at": f"{observations[0]['observation_month']}T00:00:00+00:00",
            "monthly_observations": observations,
            "fetched_at": fetched_at.astimezone(timezone.utc).isoformat(),
            "scope": f"microsoft-ads:US:English:{NETWORK}",
            "source_url": KEYWORD_IDEAS_URL,
            "seed_queries": list(request_seeds),
        }
        if len(observations) < HISTORY_MONTHS:
            candidate["quality_flags"] = ["INSUFFICIENT_MONTHLY_HISTORY"]
        competition = idea.get("Competition")
        if isinstance(competition, str) and len(competition) <= 32:
            candidate["advertiser_competition"] = competition
        if key in conflicted:
            rejected += 1
            continue
        existing = records.get(key)
        if existing is not None:
            if existing["monthly_observations"] != observations:
                records.pop(key)
                conflicted.add(key)
                rejected += 2
            elif key in records:
                existing["duplicate_idea_count"] = existing.get("duplicate_idea_count", 1) + 1
            continue
        records[key] = candidate
    return list(records.values()), rejected


class MicrosoftAdsAdInsightAdapter:
    """One OAuth refresh plus one bounded bulk keyword-ideas request."""

    def __init__(self, config: MicrosoftAdsConfig, *, client: httpx.AsyncClient | None = None,
                 clock=lambda: datetime.now(timezone.utc)):
        self.config = config
        self.client = client
        self.clock = clock

    async def fetch(self, seeds: list[str]) -> dict[str, Any]:
        if not isinstance(self.config, MicrosoftAdsConfig) or not callable(self.clock):
            raise MicrosoftAdsError("MICROSOFT_ADS_CONFIG_INVALID")
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=20, follow_redirects=False)
        try:
            response = await client.post(
                TOKEN_URL,
                data={
                    "client_id": self.config.client_id,
                    "client_secret": self.config.client_secret,
                    "refresh_token": self.config.refresh_token,
                    "grant_type": "refresh_token",
                    "scope": OAUTH_SCOPE,
                },
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
            if response.status_code != 200:
                raise MicrosoftAdsError("MICROSOFT_ADS_OAUTH_FAILED", status=response.status_code)
            token_payload = response.json()
            access_token = token_payload.get("access_token") if isinstance(token_payload, dict) else None
            if not isinstance(access_token, str) or not access_token.strip():
                raise MicrosoftAdsError("MICROSOFT_ADS_OAUTH_RESPONSE_INVALID")
            request = build_request(seeds, location_id=self.config.us_location_id, now=self.clock())
            response = await client.post(
                KEYWORD_IDEAS_URL,
                json=request,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "CustomerId": self.config.customer_id,
                    "CustomerAccountId": self.config.account_id,
                    "DeveloperToken": self.config.developer_token,
                    "Content-Type": "application/json",
                },
            )
            if response.status_code != 200:
                raise MicrosoftAdsError("MICROSOFT_ADS_KEYWORD_IDEAS_FAILED",
                                        status=response.status_code)
            try:
                payload = response.json()
            except ValueError:
                raise MicrosoftAdsError("MICROSOFT_ADS_RESPONSE_INVALID",
                                        status=response.status_code) from None
            fetched_at = self.clock()
            records, rejected = normalize_ideas(payload, fetched_at=fetched_at,
                                                seeds=seeds, now=fetched_at)
            incomplete_history = any(
                "INSUFFICIENT_MONTHLY_HISTORY" in record.get("quality_flags", [])
                for record in records
            )
            tracking_id = response.headers.get("TrackingId")
            return {
                "status": ("PARTIAL" if records and (rejected or incomplete_history)
                           else "SUCCESS" if records else "FAILED"),
                "records": records,
                "record_count": len(records),
                "rejected_count": rejected,
                "error_code": None if records else "MICROSOFT_ADS_NO_VALID_RECORDS",
                "provider_request_count": 1,
                "coverage": {
                    "provider_id": PROVIDER_ID,
                    "transport_id": TRANSPORT_ID,
                    "country": "US",
                    "language": "English",
                    "network": NETWORK,
                    "network_label": "Microsoft Advertising owned and operated network",
                    "history_months_requested": HISTORY_MONTHS,
                    "history_months_incomplete": incomplete_history,
                    "seeds_requested": len(seeds),
                    "provider_ideas_returned": len(payload["KeywordIdeas"]),
                    "accepted_records": len(records),
                    "rejected_records": rejected,
                    "provider_tracking_id": tracking_id if isinstance(tracking_id, str) else None,
                    "provider_request_count": 1,
                    "http_request_count": 2,
                },
            }
        except httpx.TimeoutException:
            raise MicrosoftAdsError("MICROSOFT_ADS_TIMEOUT") from None
        except httpx.HTTPError:
            raise MicrosoftAdsError("MICROSOFT_ADS_TRANSPORT_ERROR") from None
        except (ValueError, TypeError):
            raise MicrosoftAdsError("MICROSOFT_ADS_RESPONSE_INVALID") from None
        finally:
            if owns_client:
                await client.aclose()
