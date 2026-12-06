"""Fixed Google LIVE limits and legacy policy values for safe migration."""

from dataclasses import dataclass


@dataclass(frozen=True)
class GoogleLiveSettings:
    """Static limits; legacy fields only reproduce persisted predecessor policies."""

    serpapi_daily_budget: int = 6
    serpapi_monthly_budget: int = 180
    rss_daily_budget: int = 30
    rss_monthly_budget: int = 900
    fetch_starts_per_hour: int = 60
    bing_daily_budget: int = 3

    @classmethod
    def from_environment(cls, _environ=None):
        """Keep the historic factory shape without reading retired quota ENV."""
        return cls()
