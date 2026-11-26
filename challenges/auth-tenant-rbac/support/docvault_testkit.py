"""Test helpers for DocVault. Independent of the code under test: tokens are
minted here with the standard library, so tests never rely on the candidate's
own signing code to construct attack inputs."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json

import pytest

SECRET = b"test-secret-do-not-use-in-production"
NOW = 1_700_000_000


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def sign(payload: str, secret: bytes = SECRET) -> str:
    return b64(hmac.new(secret, payload.encode("ascii"), hashlib.sha256).digest())


def make_token(claims: dict, secret: bytes = SECRET) -> str:
    payload = b64(json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{payload}.{sign(payload, secret)}"


def claims(sub: str = "alice", tenant: str = "acme", role: str = "editor", **extra) -> dict:
    data = {"sub": sub, "tenant": tenant, "role": role, "iat": NOW - 60, "exp": NOW + 3600}
    data.update(extra)
    return data


def token(sub: str = "alice", tenant: str = "acme", role: str = "editor", **extra) -> str:
    return make_token(claims(sub, tenant, role, **extra))


class Clock:
    def __init__(self, now: int = NOW):
        self.now = now

    def __call__(self) -> int:
        return self.now


def expect_raises(exc_type, reason: str, fn, *args, **kwargs):
    """Like pytest.raises, but the failure message says *why* it should have raised."""
    try:
        result = fn(*args, **kwargs)
    except exc_type as exc:
        return exc
    except Exception as exc:  # wrong exception type
        pytest.fail(f"{reason}: expected {exc_type.__name__}, got {type(exc).__name__}: {exc}")
    pytest.fail(f"{reason}: expected {exc_type.__name__}, but the call succeeded and returned {result!r}")
