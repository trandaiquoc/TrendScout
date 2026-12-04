"""Shared AI provider types and content-free error diagnostics."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime


@dataclass(frozen=True)
class VerifiedModel:
    model_id: str
    provider_id: str
    provider_name: str
    provider_tag: str
    context_tokens: int
    max_output_tokens: int
    supports_json_schema: bool


class AIProviderError(RuntimeError):
    """A sanitized provider failure; response bodies and prompt text are discarded."""

    def __init__(self, code: str, *, retry_at: str | None = None, usage=None,
                 diagnostics=None):
        allowed = {
            "AI_KEY_MISSING", "AI_MODEL_UNAVAILABLE", "AI_PROVIDER_ACCESS_DENIED",
            "AI_POLICY_DENIED", "AI_RATE_LIMITED", "AI_PROVIDER_UNAVAILABLE",
            "AI_INVALID_OUTPUT",
        }
        safe = code if code in allowed else "AI_PROVIDER_UNAVAILABLE"
        super().__init__(safe)
        self.code = safe
        self.retry_at = retry_at
        self.usage = usage if isinstance(usage, dict) else None
        self.diagnostics = sanitize_provider_diagnostics(diagnostics)


def safe_provider_error_fields(payload):
    """Extract bounded error identifiers without retaining provider messages."""
    if not isinstance(payload, dict):
        return {}
    error = payload.get("error")
    if not isinstance(error, dict):
        errors = payload.get("errors")
        error = errors[0] if isinstance(errors, list) and errors else None
    if not isinstance(error, dict):
        return {}
    result = {}
    for key in ("type", "code", "param"):
        value = error.get(key)
        if type(value) is int and 0 <= value <= 1_000_000:
            result[f"provider_error_{key}"] = value
        elif (isinstance(value, str) and len(value) <= 80
              and re.fullmatch(r"[A-Za-z0-9_.-]+", value)):
            result[f"provider_error_{key}"] = value
    return result


def sanitize_provider_diagnostics(value):
    """Retain only bounded routing metadata suitable for persisted job records."""
    if not isinstance(value, dict):
        return None
    transport_classes = {
        "CloseError", "ConnectError", "LocalProtocolError", "NetworkError",
        "ProxyError", "ReadError", "RemoteProtocolError", "WriteError",
    }
    transport_cause_classes = {
        "ConnectionRefusedError", "ConnectionResetError", "gaierror", "SSLError",
        "PermissionError", "TimeoutError", "OSError", "error",
    }
    result = {}
    status = value.get("http_status")
    if type(status) is int and 100 <= status <= 599:
        result["http_status"] = status
    for key in ("provider_error_type", "provider_error_code", "provider_error_param"):
        item = value.get(key)
        if (type(item) is int and 0 <= item <= 1_000_000) or (
                isinstance(item, str) and len(item) <= 80
                and re.fullmatch(r"[A-Za-z0-9_.-]+", item)):
            result[key] = item
    for key in ("provider", "model"):
        item = value.get(key)
        if (isinstance(item, str) and len(item) <= 100
                and re.fullmatch(r"[A-Za-z0-9@._:/-]+", item)):
            result[key] = item
    step = value.get("failed_routing_step")
    if isinstance(step, str) and re.fullmatch(r"[A-Za-z0-9 _./:-]{1,80}", step):
        result["failed_routing_step"] = step
    provider_attempts = value.get("provider_attempts")
    if isinstance(provider_attempts, list):
        safe_attempts = []
        for item in provider_attempts[:2]:
            if not isinstance(item, dict):
                continue
            safe_item = {}
            for key in ("provider", "model"):
                candidate = item.get(key)
                if (isinstance(candidate, str) and len(candidate) <= 100
                        and re.fullmatch(r"[A-Za-z0-9@._:/-]+", candidate)):
                    safe_item[key] = candidate
            code = item.get("error_code")
            if isinstance(code, str) and re.fullmatch(r"AI_[A-Z_]{1,60}", code):
                safe_item["error_code"] = code
            if item.get("transport_error") in {"TIMEOUT", "NETWORK", "PROTOCOL"}:
                safe_item["transport_error"] = item["transport_error"]
            if item.get("transport_class") in transport_classes:
                safe_item["transport_class"] = item["transport_class"]
            if item.get("transport_cause_class") in transport_cause_classes:
                safe_item["transport_cause_class"] = item["transport_cause_class"]
            transport_errno = item.get("transport_errno")
            if type(transport_errno) is int and 0 <= transport_errno <= 65535:
                safe_item["transport_errno"] = transport_errno
            status_code = item.get("http_status")
            if type(status_code) is int and 100 <= status_code <= 599:
                safe_item["http_status"] = status_code
            for key in ("provider_error_type", "provider_error_code", "provider_error_param"):
                candidate = item.get(key)
                if (type(candidate) is int and 0 <= candidate <= 1_000_000) or (
                        isinstance(candidate, str) and len(candidate) <= 80
                        and re.fullmatch(r"[A-Za-z0-9_.-]+", candidate)):
                    safe_item[key] = candidate
            nested_headers = item.get("rate_limit_headers")
            if isinstance(nested_headers, dict):
                allowed_rate_headers = {
                    "retry-after", "x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
                    "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens",
                    "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens",
                }
                safe_headers = {
                    str(header).lower(): header_value
                    for header, header_value in nested_headers.items()
                    if (isinstance(header, str) and header.lower() in allowed_rate_headers
                        and isinstance(header_value, str) and len(header_value) <= 64
                        and re.fullmatch(r"[0-9A-Za-z: .,_+/-]{1,64}", header_value))
                }
                if safe_headers:
                    safe_item["rate_limit_headers"] = safe_headers
            if safe_item:
                safe_attempts.append(safe_item)
        if safe_attempts:
            result["provider_attempts"] = safe_attempts
    funnel = value.get("routing_funnel")
    if isinstance(funnel, list):
        safe_funnel = []
        for item in funnel[:12]:
            if not isinstance(item, dict):
                continue
            safe_item = {}
            label = item.get("step")
            count = item.get("endpoint_count")
            if isinstance(label, str) and re.fullmatch(r"[A-Za-z0-9 _./:-]{1,80}", label):
                safe_item["step"] = label
            if type(count) is int and 0 <= count <= 1_000_000:
                safe_item["endpoint_count"] = count
            if safe_item:
                safe_funnel.append(safe_item)
        if safe_funnel:
            result["routing_funnel"] = safe_funnel
    if value.get("transport_error") in {"TIMEOUT", "NETWORK", "PROTOCOL"}:
        result["transport_error"] = value["transport_error"]
    if value.get("transport_class") in transport_classes:
        result["transport_class"] = value["transport_class"]
    if value.get("transport_cause_class") in transport_cause_classes:
        result["transport_cause_class"] = value["transport_cause_class"]
    transport_errno = value.get("transport_errno")
    if type(transport_errno) is int and 0 <= transport_errno <= 65535:
        result["transport_errno"] = transport_errno
    if value.get("finish_reason") in {"stop", "length", "content_filter", "error"}:
        result["finish_reason"] = value["finish_reason"]
    if value.get("response_state") in {
        "TRUNCATED", "REFUSED", "MISSING_CONTENT", "MALFORMED_RESPONSE",
    }:
        result["response_state"] = value["response_state"]
    for key in ("retry_after_at", "rate_limit_reset_at"):
        stamp = value.get(key)
        if isinstance(stamp, str) and len(stamp) <= 64:
            try:
                parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            except ValueError:
                continue
            if parsed.tzinfo is not None:
                result[key] = parsed.astimezone(timezone.utc).isoformat()
    rate_headers = value.get("rate_limit_headers")
    if isinstance(rate_headers, dict):
        allowed_rate_headers = {
            "retry-after", "x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
            "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens",
            "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens",
        }
        safe_rate_headers = {}
        for key, item in rate_headers.items():
            if (isinstance(key, str) and key.lower() in allowed_rate_headers
                    and isinstance(item, str) and len(item) <= 64
                    and re.fullmatch(r"[0-9A-Za-z: .,_+/-]{1,64}", item)):
                safe_rate_headers[key.lower()] = item
        if safe_rate_headers:
            result["rate_limit_headers"] = safe_rate_headers
    return result or None


def rate_limit_headers_from_response(headers):
    """Return only documented, bounded provider rate-limit response headers."""
    allowed = {
        "retry-after", "x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
        "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens",
        "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens",
    }
    result = {}
    for key, value in headers.items():
        normalized = str(key).lower()
        candidate = str(value).strip()
        if (normalized in allowed and len(candidate) <= 64
                and re.fullmatch(r"[0-9A-Za-z: .,_+/-]{1,64}", candidate)):
            result[normalized] = candidate
    return result or None


def retry_at_from_headers(headers, *, now=None, error_type=None):
    now = now or datetime.now(timezone.utc)
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if not isinstance(raw, str) or not raw.strip():
        normalized_type = str(error_type or "").casefold()
        reset_header = ("x-ratelimit-reset-tokens" if normalized_type == "tokens"
                        else "x-ratelimit-reset-requests" if normalized_type == "requests"
                        else None)
        raw = headers.get(reset_header) if reset_header else None
        if isinstance(raw, str):
            match = re.fullmatch(r"(?:(\d+(?:\.\d+)?)h)?(?:(\d+(?:\.\d+)?)m)?(?:(\d+(?:\.\d+)?)s)?", raw.strip(), re.I)
            if match and any(match.groups()):
                seconds = (float(match.group(1) or 0) * 3600
                           + float(match.group(2) or 0) * 60
                           + float(match.group(3) or 0))
                if 0 <= seconds <= 7 * 24 * 60 * 60:
                    return datetime.fromtimestamp(now.timestamp() + seconds, timezone.utc).isoformat()
        return None
    try:
        seconds = float(raw)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(raw)
        except (TypeError, ValueError, OverflowError):
            return None
        if parsed.tzinfo is None:
            return None
        if parsed < now or parsed > now + timedelta(days=7):
            return None
        return parsed.astimezone(timezone.utc).isoformat()
    if seconds < 0 or seconds > 7 * 24 * 60 * 60:
        return None
    return datetime.fromtimestamp(now.timestamp() + seconds, timezone.utc).isoformat()
