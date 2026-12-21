"""API key auth and a per-client rate limit, applied as one HTTP middleware.

The checks run before the route handler, so a request that fails auth or is
over its limit is refused before its upload body is read.
"""
import base64
import binascii
import hashlib
import hmac
import time

from starlette.requests import Request


def parse_keys(raw: str | None) -> list[str]:
    """Split a comma-separated OCR_API_KEYS value. Several keys allow rotation."""
    return [k.strip() for k in (raw or "").split(",") if k.strip()]


def presented_key(request: Request) -> str | None:
    """The key from `Authorization: Bearer <key>` or Basic auth (password = key)."""
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    scheme = scheme.lower()
    value = value.strip()
    if scheme == "bearer" and value:
        return value
    if scheme == "basic" and value:
        try:
            decoded = base64.b64decode(value, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return None
        _, sep, password = decoded.partition(":")
        return password if sep and password else None
    return None


def match_key(candidate: str | None, keys: list[str]) -> str | None:
    """Return the configured key that matches, compared in constant time."""
    if not candidate:
        return None
    found = None
    for key in keys:
        if hmac.compare_digest(candidate.encode(), key.encode()):
            found = key
    return found


def client_id(key: str | None, request: Request) -> str:
    """Rate-limit bucket: one per API key, or per client IP when auth is off."""
    if key:
        return "key:" + hashlib.sha256(key.encode()).hexdigest()[:16]
    return "ip:" + (request.client.host if request.client else "unknown")


class RateLimiter:
    """Token bucket per client: `per_minute` requests a minute, bursts up to the same number.

    State lives in this process, so with N worker processes the effective limit is N times
    higher. It runs on the event loop thread only, so it needs no lock.
    """

    MAX_CLIENTS = 10_000

    def __init__(self, per_minute: int):
        self.capacity = float(per_minute)
        self.rate = per_minute / 60.0  # tokens per second
        self._buckets: dict[str, tuple[float, float]] = {}  # client -> (tokens, last update)

    @property
    def enabled(self) -> bool:
        return self.capacity > 0

    def hit(self, client: str, now: float | None = None) -> float:
        """Take one token. Returns 0 if allowed, else seconds until the next token."""
        if not self.enabled:
            return 0.0
        now = time.monotonic() if now is None else now
        tokens, last = self._buckets.get(client, (self.capacity, now))
        tokens = min(self.capacity, tokens + (now - last) * self.rate)
        if tokens >= 1:
            self._buckets[client] = (tokens - 1, now)
            self._prune(now)
            return 0.0
        self._buckets[client] = (tokens, now)
        return (1 - tokens) / self.rate

    def _prune(self, now: float) -> None:
        # Drop clients whose buckets have refilled; they'd start full anyway.
        if len(self._buckets) <= self.MAX_CLIENTS:
            return
        full_after = self.capacity / self.rate
        self._buckets = {c: v for c, v in self._buckets.items() if now - v[1] < full_after}
