"""Trust boundary for the GPT Actions HTTP surface.

The API server had no authentication: any client that could reach the port could
create issues with the server's GitHub token. This module is the boundary, kept
pure so it can be tested without sockets.

What is checked, in order:

    key      GPT Actions sends an API key as `Authorization: Bearer ...` or
             `X-API-Key: ...`. Missing configuration fails CLOSED (503): a server
             with no key refuses writes rather than silently allowing them.
    body     size cap, JSON content type, object shape. Errors are returned as
             JSON, never as a traceback.
    rate     a per-client sliding window. It is a speed bump for a leaked key,
             not a substitute for one.

Deliberate limits, stated rather than hidden:

    * ChatGPT cannot compute an HMAC over the body, so body signing would break
      the integration. Transport integrity depends on TLS: terminate TLS here
      with a certificate, or in a tunnel/reverse proxy in front of the port.
    * HTTPServer is single-threaded, so the limiter needs no lock. Swapping in
      ThreadingHTTPServer would require one.
    * The limiter is per process. A restart forgets the window.
    * Behind a tunnel every request carries the tunnel's address, so the limit
      is effectively global rather than per caller. That is still a speed bump,
      not identity.

No file writes. No network. No subprocess.
"""

from __future__ import annotations

import hmac
import json
import ssl
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Mapping

MAX_BODY_BYTES = 64 * 1024
AUTH_HEADER = "Authorization"
ALT_AUTH_HEADER = "X-API-Key"
BEARER_PREFIX = "bearer "
PUBLIC_PATHS = frozenset({"/health", "/openapi.json"})


@dataclass(frozen=True)
class AuthResult:
    """Outcome of an authentication check. `reason` never echoes the key."""

    ok: bool
    status: int
    reason: str
    scheme: str = ""


def presented_key(headers: Mapping[str, str]) -> tuple[str, str]:
    """Return (key, scheme) from either supported header. Never logs the key."""
    auth = headers.get(AUTH_HEADER) or headers.get("authorization") or ""
    if auth.lower().startswith(BEARER_PREFIX):
        return auth[len(BEARER_PREFIX):].strip(), "bearer"
    alt = headers.get(ALT_AUTH_HEADER) or headers.get("x-api-key") or ""
    if alt.strip():
        return alt.strip(), "x-api-key"
    return "", ""


def check_auth(headers: Mapping[str, str], expected: str | None) -> AuthResult:
    """Verify the caller before any data route runs.

    An unset key is a configuration error, not an invitation: 503, fail closed.
    """
    if not expected:
        return AuthResult(
            False,
            503,
            "GPT Actions API key is not configured; data routes are disabled",
        )
    key, scheme = presented_key(headers)
    if not key:
        return AuthResult(False, 401, "missing API key")
    if not hmac.compare_digest(key.encode("utf-8"), expected.encode("utf-8")):
        return AuthResult(False, 401, "invalid API key", scheme)
    return AuthResult(True, 200, "authorised", scheme)


@dataclass(frozen=True)
class BodyResult:
    body: dict[str, Any] | None
    status: int
    reason: str = ""


def parse_body(raw: bytes, content_type: str, limit: int = MAX_BODY_BYTES) -> BodyResult:
    """Validate an inbound body. Empty means `{}`; non-object means 400."""
    if len(raw) > limit:
        return BodyResult(None, 413, f"body exceeds {limit} bytes")
    if not raw:
        return BodyResult({}, 200)
    if content_type and "application/json" not in content_type.lower():
        return BodyResult(None, 415, "Content-Type must be application/json")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return BodyResult(None, 400, "body is not valid JSON")
    if not isinstance(data, dict):
        return BodyResult(None, 400, "JSON body must be an object")
    return BodyResult(data, 200)


class SlidingWindowLimiter:
    """Per-key request limit over a fixed window.

    `allow` returns (allowed, retry_after_seconds). Time is monotonic and
    injectable so the test does not sleep.
    """

    def __init__(self, limit: int = 60, window_s: float = 60.0) -> None:
        self.limit = max(1, int(limit))
        self.window_s = max(1.0, float(window_s))
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, now: float | None = None) -> tuple[bool, float]:
        moment = time.monotonic() if now is None else float(now)
        hits = self._hits.setdefault(key, deque())
        cutoff = moment - self.window_s
        while hits and hits[0] <= cutoff:
            hits.popleft()
        if len(hits) >= self.limit:
            retry = max(0.0, hits[0] + self.window_s - moment)
            return False, round(retry, 3)
        hits.append(moment)
        return True, 0.0


def tls_context(certfile: str | None, keyfile: str | None) -> ssl.SSLContext | None:
    """Build a TLS 1.2+ server context, or None when no certificate is set."""
    if not certfile and not keyfile:
        return None
    if not certfile or not keyfile:
        raise ValueError("both a TLS certificate and a TLS key are required")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile, keyfile)
    return context
