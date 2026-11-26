"""Signed bearer tokens.

Format: ``base64url(JSON claims) + "." + base64url(HMAC-SHA256(secret, first part))``
(unpadded base64url). Claims: ``sub`` (user id), ``tenant``, ``role``,
``iat`` and ``exp`` (Unix seconds). A token is valid while ``now < exp``.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
from typing import Any

from .errors import AuthenticationError

VALID_ROLES = frozenset({"viewer", "editor", "admin"})


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise AuthenticationError("malformed token") from exc


def _signature(secret: bytes, payload: str) -> str:
    return _b64encode(hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest())


def issue_token(secret: bytes, *, sub: str, tenant: str, role: str, issued_at: int, ttl_seconds: int) -> str:
    claims = {"sub": sub, "tenant": tenant, "role": role, "iat": issued_at, "exp": issued_at + ttl_seconds}
    payload = _b64encode(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{payload}.{_signature(secret, payload)}"


def verify_token(secret: bytes, token: str, *, now: int) -> dict[str, Any]:
    """Return the token's claims, or raise AuthenticationError."""
    if not isinstance(token, str) or token.count(".") != 1:
        raise AuthenticationError("malformed token")
    payload, signature = token.split(".")
    if not payload.isascii() or not signature.isascii():
        raise AuthenticationError("malformed token")

    # Compare the *whole* signature in constant time. A prefix comparison
    # accepts truncated (or empty) signatures, i.e. forged tokens.
    expected = _signature(secret, payload)
    if not hmac.compare_digest(expected.encode("ascii"), signature.encode("ascii")):
        raise AuthenticationError("invalid signature")

    try:
        claims = json.loads(_b64decode(payload))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AuthenticationError("malformed token") from exc
    if not isinstance(claims, dict):
        raise AuthenticationError("malformed token")

    exp = claims.get("exp")
    # bool is a subclass of int; reject it explicitly.
    if not isinstance(exp, int) or isinstance(exp, bool):
        raise AuthenticationError("token has no valid expiry")
    if now >= exp:
        raise AuthenticationError("token expired")

    for name in ("sub", "tenant", "role"):
        if not isinstance(claims.get(name), str) or not claims[name]:
            raise AuthenticationError(f"missing or invalid claim: {name}")
    if claims["role"] not in VALID_ROLES:
        raise AuthenticationError("unknown role")
    return claims
