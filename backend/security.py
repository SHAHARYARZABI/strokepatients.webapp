"""Security helpers: token/code generation, hashing, Supabase JWT verification."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Any, Dict

import jwt
from jwt import PyJWKClient

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O/1/I ambiguity
PATIENT_CODE_PREFIX = "SP-"


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def random_code(length: int = 6) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def new_patient_code() -> str:
    return PATIENT_CODE_PREFIX + random_code(6)


def normalize_code(code: str) -> str:
    return "".join(ch for ch in code.upper().strip() if ch.isalnum())


# ---------------------------------------------------------------------------
# Supabase JWT verification (asymmetric JWKS, ES256)
# ---------------------------------------------------------------------------
_jwk_clients: Dict[str, PyJWKClient] = {}
_jwk_lock = threading.Lock()


def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    with _jwk_lock:
        client = _jwk_clients.get(jwks_url)
        if client is None:
            try:
                client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300, timeout=10)
            except TypeError:  # older PyJWT without timeout arg
                client = PyJWKClient(jwks_url, cache_keys=True, lifespan=300)
            _jwk_clients[jwks_url] = client
    return client


def verify_supabase_jwt(token: str, settings: Any) -> Dict[str, Any]:
    """Verify a Supabase access token against the project's JWKS."""
    signing_key = _get_jwk_client(settings.supabase_jwks_url).get_signing_key_from_jwt(token)
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=["ES256", "RS256"],
        audience=settings.jwt_aud,
        issuer=settings.jwt_issuer,
        options={"require": ["exp", "sub", "aud", "iss"]},
    )


# ---------------------------------------------------------------------------
# Small in-memory rate limiter (per process)
# ---------------------------------------------------------------------------
class RateLimiter:
    def __init__(self) -> None:
        self._hits: Dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_sec: int) -> bool:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_sec:
                q.popleft()
            if len(q) >= limit:
                return False
            q.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


# ---------------------------------------------------------------------------
# In-memory one-time WebSocket tickets (single-process)
# ---------------------------------------------------------------------------
class TicketStore:
    def __init__(self) -> None:
        self._tickets: Dict[str, Dict[str, Any]] = {}
        self._lock = threading.Lock()

    def issue(self, data: Dict[str, Any], ttl_sec: int = 60) -> str:
        ticket = random_token(24)
        with self._lock:
            now = time.time()
            for key in [k for k, v in self._tickets.items() if v["exp"] < now]:
                self._tickets.pop(key, None)
            self._tickets[ticket] = {**data, "exp": now + ttl_sec}
        return ticket

    def consume(self, ticket: str) -> Dict[str, Any] | None:
        with self._lock:
            data = self._tickets.pop(ticket, None)
        if not data or data["exp"] < time.time():
            return None
        return data
