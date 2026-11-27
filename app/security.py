from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from collections import defaultdict, deque
from typing import Callable
from urllib.parse import urlsplit

from cryptography.fernet import Fernet, InvalidToken
from starlette.datastructures import MutableHeaders
from starlette.requests import Request

CSP = (
    "default-src 'none'; "
    "script-src 'self' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src data:; "
    "connect-src 'self'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'none'; "
    "object-src 'none'"
)


class TokenBox:
    """Encrypts small dicts (Google tokens) so they can ride in the session cookie."""

    def __init__(self, secret: str):
        digest = hashlib.sha256(b"family-calendar-token-box:" + secret.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(digest))

    def seal(self, data: dict) -> str:
        return self._fernet.encrypt(json.dumps(data).encode()).decode()

    def open(self, value: str) -> dict | None:
        if not value:
            return None
        try:
            data = json.loads(self._fernet.decrypt(value.encode()))
        except (InvalidToken, ValueError):
            return None
        return data if isinstance(data, dict) else None


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def csrf_ok(session_token: str | None, header_token: str | None) -> bool:
    if not session_token or not header_token:
        return False
    return hmac.compare_digest(session_token.encode(), header_token.encode())


def _origin(url: str) -> str | None:
    parts = urlsplit(url)
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def same_origin(request: Request, base_url: str) -> bool:
    expected = _origin(base_url)
    origin = request.headers.get("origin")
    if origin:
        return origin.lower() == expected
    referer = request.headers.get("referer")
    if referer:
        return _origin(referer) == expected
    return False


class RateLimiter:
    PRUNE_ABOVE = 1024

    def __init__(
        self,
        max_calls: int,
        per_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
    ):
        self._max = max_calls
        self._window = per_seconds
        self._clock = clock
        self._max_keys = max_keys
        self._last_prune = clock()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def __len__(self) -> int:
        return len(self._hits)

    def allow(self, key: str) -> bool:
        now = self._clock()
        hits = self._hits[key]
        while hits and now - hits[0] >= self._window:
            hits.popleft()
        if len(hits) >= self._max:
            return False
        hits.append(now)
        self._trim(now)
        return True

    def _trim(self, now: float) -> None:
        # Forget idle keys at most once per window, and hard-cap memory so a flood of
        # distinct keys cannot grow it without bound (worst case: limits reset).
        if len(self._hits) > self.PRUNE_ABOVE and now - self._last_prune >= self._window:
            self._last_prune = now
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self._window]:
                del self._hits[k]
        if len(self._hits) > self._max_keys:
            self._hits.clear()


def client_ip(request: Request) -> str:
    """Best-effort client address for rate limiting.

    Behind Render's proxy the right-most X-Forwarded-For entry is the one the proxy added;
    anything to its left is supplied by the client and must not be trusted.
    """
    forwarded = request.headers.get("x-forwarded-for", "")
    last = forwarded.split(",")[-1].strip() if forwarded else ""
    if last:
        return last
    return request.client.host if request.client else "unknown"


class SecurityHeadersMiddleware:
    def __init__(self, app, secure: bool):
        self.app = app
        self.secure = secure

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        is_static = scope.get("path", "").startswith("/static/")

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = CSP
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
                headers["X-Frame-Options"] = "DENY"
                if self.secure:
                    headers["Strict-Transport-Security"] = "max-age=31536000"
                if not is_static:
                    headers["Cache-Control"] = "no-store"
            await send(message)

        await self.app(scope, receive, send_with_headers)
