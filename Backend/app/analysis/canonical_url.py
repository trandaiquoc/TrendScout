"""Canonicalize untrusted source URLs without fetching their destinations."""

from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit


def canonical_url(value: object) -> str:
    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError("Invalid result URL")
    if any(ord(char) < 33 or ord(char) == 127 for char in value):
        raise ValueError("Invalid result URL")
    try:
        parsed = urlsplit(value)
        host = parsed.hostname
        port = parsed.port
        if (parsed.scheme.lower() not in {"http", "https"} or not host
                or parsed.username is not None or parsed.password is not None):
            raise ValueError("Invalid result URL")
        host = host.encode("idna").decode("ascii").lower()
        if ":" in host:
            host = f"[{host}]"
        if port is not None and (parsed.scheme.lower(), port) not in {
                ("http", 80), ("https", 443)}:
            host += f":{port}"
        pairs = parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=100)
        sensitive = {"api_key", "apikey", "access_token", "token", "password", "authorization"}
        if any(key.lower() in sensitive for key, _ in pairs):
            raise ValueError("Sensitive URL parameter")
        pairs = [(key, item) for key, item in pairs if not key.lower().startswith("utm_")
                 and key.lower() not in {"gclid", "fbclid"}]
        return urlunsplit((parsed.scheme.lower(), host, parsed.path or "/",
                           urlencode(pairs), ""))
    except (ValueError, UnicodeError):
        raise ValueError("Invalid result URL") from None
