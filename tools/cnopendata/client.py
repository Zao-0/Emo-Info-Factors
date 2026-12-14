"""Small HTTPS client for official CnOpenData Guba and Xueqiu endpoints.

The API shop publishes a generic Bearer example, not an endpoint-specific
authentication specification. Authentication mode is therefore explicit and is
not automatically retried using alternative credential locations.
"""

from __future__ import annotations

import json
import math
import re
import socket
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, ProxyHandler

HOST = "https://apiopendata.com"
ENDPOINTS = {"posts": "/api/guba_posts", "replies": "/api/guba_reply",
             "xueqiu_posts": "/api/xueqiu_posts"}
AUTH_MODES = ("bearer", "token-header", "token-query")
SECRET_KEYS = {"token", "api_key", "apikey", "authorization", "access_token", "password", "cookie", "secret"}
MAX_RESPONSE_BYTES = 10 * 1024 * 1024


def _finite_json_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def _reject_json_constant(value: str) -> None:
    raise ValueError("Nonstandard JSON numeric constant")


def workspace_root() -> Path:
    return Path(__file__).resolve().parents[2]


class APIError(RuntimeError):
    """Safe diagnostic: never includes transport exceptions, URLs or bodies."""

    def __init__(self, kind: str, *, http_status: int | None = None,
                 api_code: int | str | None = None, attempts: int = 1,
                 provider_message: str | None = None, retry_after_seconds: float | None = None):
        self.kind = kind
        self.http_status = http_status
        self.api_code = api_code if isinstance(api_code, int) else None
        self.attempts = attempts
        self.provider_message = provider_message
        self.retry_after_seconds = retry_after_seconds
        try:
            self.retry_not_before = ((datetime.now(timezone.utc) + timedelta(seconds=retry_after_seconds)).isoformat().replace("+00:00", "Z")
                                     if retry_after_seconds is not None else None)
        except OverflowError:
            self.retry_not_before = None
        super().__init__(f"CnOpenData request failed ({kind}; HTTP={http_status}; code={self.api_code}; attempts={attempts})")

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "http_status": self.http_status,
                "api_code": self.api_code, "attempts": self.attempts,
                "provider_message": self.provider_message,
                "retry_after_seconds": self.retry_after_seconds, "retry_not_before": self.retry_not_before}


def load_token(path: Path | str | None = None) -> str:
    """Read the user's file at runtime. Error messages never expose its text."""
    path = Path(path) if path is not None else workspace_root() / "cnOpenDataAPI.txt"
    try:
        value = path.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeError):
        raise APIError("credential_file_unreadable", attempts=0) from None
    if value.lower().startswith("bearer "):
        value = value[7:].strip()
    else:
        match = re.fullmatch(r"(?:token|api[_ -]?key)\s*[:=]\s*(.+)", value, flags=re.I)
        if match:
            value = match.group(1).strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1]
    if not value or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise APIError("credential_file_invalid", attempts=0)
    return value


def sanitize(value: Any, token: str) -> tuple[Any, int]:
    """Remove credential fields and any exact/URL-encoded echoed credential."""
    count = 0
    variants = {token, quote(token, safe=""), quote(token, safe="").lower()} if token else set()

    def walk(item: Any) -> Any:
        nonlocal count
        if isinstance(item, dict):
            result = {}
            for key, child in item.items():
                safe_key = walk(key) if isinstance(key, str) else key
                if str(key).lower().replace("-", "_") in SECRET_KEYS:
                    count += 1
                    result[safe_key] = "[REDACTED]"
                else:
                    result[safe_key] = walk(child)
            return result
        if isinstance(item, list):
            return [walk(child) for child in item]
        if isinstance(item, str):
            for secret in variants:
                if secret and secret in item:
                    count += item.count(secret)
                    item = item.replace(secret, "[REDACTED]")
        return item

    return walk(value), count


def validate_params(params: Mapping[str, Any]) -> dict[str, Any]:
    """Permit explicit public query parameters, never embedded credentials."""
    if not isinstance(params, Mapping):
        raise ValueError("params must be a JSON object")
    result = dict(params)
    for key, value in result.items():
        if not isinstance(key, str) or not key or key.lower().replace("-", "_") in SECRET_KEYS:
            raise ValueError("Query parameter names must be nonempty and must not contain credentials")
        values = value if isinstance(value, list) else [value]
        for entry in values:
            if entry is None or not isinstance(entry, (str, int, float, bool)):
                raise ValueError("Query parameters must contain scalar values or scalar lists")
            if isinstance(entry, float) and not math.isfinite(entry):
                raise ValueError("Query parameters cannot contain non-finite numbers")
    return result


@dataclass(repr=False)
class HTTPResponse:
    status: int
    body: bytes = field(repr=False)
    headers: Mapping[str, str] = field(default_factory=dict, repr=False)


@dataclass(repr=False)
class FetchResult:
    payload: Any
    http_status: int
    api_code: int | None
    application_status: str
    observed_at: str
    attempts: int
    redactions_applied: int


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def urllib_transport(url: str, headers: Mapping[str, str], timeout: float,
                     max_bytes: int, *, direct: bool = False) -> HTTPResponse:
    request = Request(url, headers=dict(headers), method="GET")
    handlers = [_NoRedirect()]
    if direct:
        handlers.append(ProxyHandler({}))
    try:
        response = build_opener(*handlers).open(request, timeout=timeout)
    except HTTPError as error:
        response = error
    with response:
        body = response.read(max_bytes + 1)
        if len(body) > max_bytes:
            raise APIError("response_too_large", http_status=response.code)
        return HTTPResponse(response.code, body, dict(response.headers.items()))


def direct_urllib_transport(url: str, headers: Mapping[str, str], timeout: float,
                            max_bytes: int) -> HTTPResponse:
    """Process-local direct HTTPS; normal certificate checks and redirect policy apply."""
    return urllib_transport(url, headers, timeout, max_bytes, direct=True)


class CnOpenDataClient:
    def __init__(self, token: str, *, auth_mode: str = "bearer", timeout: float = 20,
                 max_retries: int = 2, max_response_bytes: int = MAX_RESPONSE_BYTES,
                 transport: Callable[..., HTTPResponse] = urllib_transport,
                 sleep: Callable[[float], None] = time.sleep):
        if not token or any(ch.isspace() or ord(ch) < 32 for ch in token):
            raise ValueError("A nonempty single-line credential is required")
        if auth_mode not in AUTH_MODES:
            raise ValueError("Unsupported authentication mode")
        if not math.isfinite(timeout) or not 0 < timeout <= 60:
            raise ValueError("timeout must be between 0 and 60 seconds")
        if not 0 <= max_retries <= 5:
            raise ValueError("max_retries must be between 0 and 5")
        if not 1 <= max_response_bytes <= 50 * 1024 * 1024:
            raise ValueError("response byte limit must be between 1 and 50 MiB")
        self._token = token
        self.auth_mode = auth_mode
        self.timeout = timeout
        self.max_retries = max_retries
        self.max_response_bytes = max_response_bytes
        self._transport = transport
        self._sleep = sleep

    def __repr__(self):
        return f"CnOpenDataClient(host={HOST!r}, auth_mode={self.auth_mode!r}, credential='[REDACTED]')"

    def redact(self, value: Any) -> tuple[Any, int]:
        return sanitize(value, self._token)

    def _retry_delay(self, attempt: int, headers: Mapping[str, str]) -> float:
        retry_after = next((v for k, v in headers.items() if k.lower() == "retry-after"), None)
        if retry_after:
            try:
                value = float(retry_after)
                if math.isfinite(value):
                    return max(0.0, value)
            except (TypeError, ValueError):
                try:
                    deadline = parsedate_to_datetime(retry_after)
                    return max(0.0, (deadline - datetime.now(timezone.utc)).total_seconds())
                except (TypeError, ValueError, OverflowError):
                    pass
        return min(30.0, 2.0 ** (attempt - 1))

    def fetch(self, endpoint: str, params: Mapping[str, Any] | None = None) -> FetchResult:
        if endpoint not in ENDPOINTS:
            raise ValueError("Unsupported CnOpenData endpoint")
        query = validate_params(params or {})
        safe_query, redactions = self.redact(query)
        if redactions:
            raise ValueError("Public query parameters cannot contain the API credential")
        headers = {"Accept": "application/json", "User-Agent": "FinLM-CnOpenData/0.1"}
        if self.auth_mode == "bearer":
            headers["Authorization"] = "Bearer " + self._token
        elif self.auth_mode == "token-header":
            headers["token"] = self._token
        else:
            query["token"] = self._token
        url = HOST + ENDPOINTS[endpoint]
        if query:
            url += "?" + urlencode(query, doseq=True)
        for attempt in range(1, self.max_retries + 2):
            response_headers: Mapping[str, str] = {}
            retryable = False
            try:
                response = self._transport(url, headers, self.timeout, self.max_response_bytes)
                response_headers = response.headers
                if len(response.body) > self.max_response_bytes:
                    raise APIError("response_too_large", http_status=response.status, attempts=attempt)
                if 300 <= response.status < 400:
                    raise APIError("redirect_rejected", http_status=response.status, attempts=attempt)
                if response.status in (401, 403):
                    raise APIError("authentication_or_permission_denied", http_status=response.status, attempts=attempt)
                if not 200 <= response.status < 300:
                    retryable = response.status in (429, 500, 502, 503, 504)
                    raise APIError("rate_limited" if response.status == 429 else "http_error",
                                   http_status=response.status, attempts=attempt)
                try:
                    payload = json.loads(response.body.decode("utf-8-sig"),
                                         parse_float=_finite_json_float,
                                         parse_constant=_reject_json_constant)
                except (ValueError, UnicodeError):
                    raise APIError("invalid_json_response", http_status=response.status, attempts=attempt) from None
                if not isinstance(payload, (dict, list)):
                    raise APIError("unexpected_json_shape", http_status=response.status, attempts=attempt)
                raw_code = payload.get("code") if isinstance(payload, dict) else None
                code = int(raw_code) if isinstance(raw_code, (str, int)) and str(raw_code).isdigit() else None
                if isinstance(payload, dict) and payload.get("success") is False:
                    error_id = payload.get("errorId")
                    error_code = int(error_id) if isinstance(error_id, (str, int)) and str(error_id).isdigit() else None
                    safe_message, _ = self.redact(payload.get("errorMessage"))
                    safe_message = safe_message[:500] if isinstance(safe_message, str) else None
                    retryable = error_code in (50001, 50002)
                    kind = "rate_limited" if error_code == 50001 else "api_error"
                    if error_code in (40001, 40002):
                        kind = "authentication_or_permission_denied"
                    raise APIError(kind, http_status=response.status, api_code=error_code,
                                   attempts=attempt, provider_message=safe_message)
                if isinstance(payload, dict) and "code" in payload and code != 0:
                    retryable = code in (50001, 50002)
                    kind = "authentication_or_permission_denied" if code in (40001, 40002) else "api_error"
                    if code == 50001:
                        kind = "rate_limited"
                    raise APIError(kind, http_status=response.status, api_code=code, attempts=attempt)
                cleaned, count = self.redact(payload)
                return FetchResult(cleaned, response.status, code,
                                   "api_success" if code == 0 or (isinstance(payload, dict) and payload.get("success") is True) else "http_success_unverified_envelope",
                                   datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                                   attempt, count)
            except (URLError, TimeoutError, socket.timeout, ConnectionError, OSError):
                retryable = True
                error = APIError("network_error", attempts=attempt)
            except APIError as caught:
                error = APIError(caught.kind, http_status=caught.http_status, api_code=caught.api_code,
                                 attempts=attempt, provider_message=caught.provider_message)
            delay = self._retry_delay(attempt, response_headers) if retryable else 0
            if delay > 60:
                raise APIError("retry_deferred", http_status=error.http_status, api_code=error.api_code,
                               attempts=attempt, provider_message="Retry-After exceeds this run's 60-second wait budget",
                               retry_after_seconds=delay) from None
            if not retryable or attempt > self.max_retries:
                raise error from None
            self._sleep(delay)
        raise AssertionError("Unreachable retry state")
