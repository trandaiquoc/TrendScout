"""Safe Google Trends provider errors for the supported bulk and RSS sources."""


class GoogleTrendsError(Exception):
    def __init__(self, code: str, *, status: int | None = None,
                 retryable: bool = False, retry_after: float | None = None):
        self.code = code
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after
        super().__init__(f"Google Trends request failed: {code}")
