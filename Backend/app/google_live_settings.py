"""Typed, fail-closed settings for the local Google LIVE composition."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping


def _environment(environ: Mapping[str, str] | None) -> Mapping[str, str]:
    if environ is not None:
        return environ
    import os

    return os.environ


def _bounded_int(environment: Mapping[str, str], name: str, default: int,
                  low: int, high: int) -> int:
    try:
        value = int(environment.get(name, str(default)))
    except (TypeError, ValueError):
        raise ValueError(f"Invalid integer setting: {name}") from None
    if not low <= value <= high:
        raise ValueError(f"Out-of-range integer setting: {name}")
    return value


@dataclass(frozen=True)
class GoogleLiveSettings:
    serpapi_daily_budget: int = 6
    serpapi_monthly_budget: int = 180
    rss_daily_budget: int = 30
    rss_monthly_budget: int = 900
    fetch_starts_per_hour: int = 60
    bing_daily_budget: int = 3

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None):
        environment = _environment(environ)
        return cls(
            serpapi_daily_budget=_bounded_int(
                environment, "TREND_SCOUT_SERPAPI_DAILY_BUDGET", 6, 1, 10
            ),
            serpapi_monthly_budget=_bounded_int(
                environment, "TREND_SCOUT_SERPAPI_MONTHLY_BUDGET", 180, 1, 180
            ),
            rss_daily_budget=_bounded_int(
                environment, "TREND_SCOUT_GOOGLE_RSS_DAILY_BUDGET", 30, 1, 30
            ),
            rss_monthly_budget=_bounded_int(
                environment, "TREND_SCOUT_GOOGLE_RSS_MONTHLY_BUDGET", 900, 1, 900
            ),
            fetch_starts_per_hour=_bounded_int(
                environment, "TREND_SCOUT_GOOGLE_FETCHES_PER_HOUR", 60, 1, 60
            ),
            bing_daily_budget=_bounded_int(
                environment, "TREND_SCOUT_BING_SERPAPI_DAILY_BUDGET", 3, 1, 3
            ),
        )
