"""In-memory fake of the Payments API, used as the client's Transport in tests.

Behaves like the real API: authenticates the bearer key, deduplicates POSTs
by Idempotency-Key, returns lower-case currencies and extra fields, and pages
list results with opaque cursors. Tests can *script* faults that are consumed
before normal handling:

* a ``Response``            -> returned as-is (e.g. 503 with Retry-After)
* an exception instance     -> raised (e.g. TransportTimeout)
* ``COMMIT_THEN_TIMEOUT``   -> the request is processed normally (the charge
  is created) and *then* the response is lost with a TransportTimeout.
"""

from __future__ import annotations

import itertools
from typing import Any

import pytest

from payclient.transport import Request, Response, TransportTimeout

API_KEY = "sk_test_51abc"
COMMIT_THEN_TIMEOUT = "commit-then-timeout"


def error(status: int, code: str, message: str = "", headers: dict | None = None) -> Response:
    return Response(status=status, body={"error": {"code": code, "message": message or code}}, headers=headers or {})


class FakePaymentsAPI:
    def __init__(self, api_key: str = API_KEY):
        self.api_key = api_key
        self.requests: list[Request] = []
        self.charges: list[dict[str, Any]] = []
        self._by_key: dict[str, dict[str, Any]] = {}
        self._scripts: list[tuple[str, str, list[Any]]] = []
        self._ids = itertools.count(1)

    # -- test controls ------------------------------------------------------------
    def script(self, method: str, path: str, *actions: Any) -> None:
        self._scripts.append((method, path, list(actions)))

    def seed(self, customer: str, count: int, amount: int = 1000) -> list[str]:
        ids = []
        for _ in range(count):
            ids.append(self._create({"amount": amount, "currency": "usd", "customer": customer})["id"])
        return ids

    def requests_to(self, method: str, path: str) -> list[Request]:
        return [r for r in self.requests if r.method == method and r.path == path]

    # -- Transport ------------------------------------------------------------------
    def send(self, request: Request) -> Response:
        self.requests.append(request)
        for method, path, actions in self._scripts:
            if method == request.method and path == request.path and actions:
                action = actions.pop(0)
                if action == COMMIT_THEN_TIMEOUT:
                    self._handle(request)
                    raise TransportTimeout("response lost after the server committed")
                if isinstance(action, BaseException):
                    raise action
                return action
        return self._handle(request)

    # -- server behaviour -------------------------------------------------------------
    def _create(self, body: dict[str, Any]) -> dict[str, Any]:
        charge = {
            "id": f"ch_{next(self._ids):04d}",
            "object": "charge",
            "amount": body["amount"],
            "currency": body["currency"].lower(),
            "customer": body["customer"],
            "status": "succeeded",
            "livemode": False,
            "metadata": {},
        }
        self.charges.append(charge)
        return charge

    def _handle(self, request: Request) -> Response:
        if request.header("Authorization") != f"Bearer {self.api_key}":
            return error(401, "unauthorized", "invalid API key")

        if request.method == "POST" and request.path == "/v1/charges":
            key = request.header("Idempotency-Key")
            if not key:
                return error(400, "idempotency_key_required")
            if key in self._by_key:
                return Response(200, dict(self._by_key[key]), {"Idempotent-Replayed": "true"})
            body = request.json or {}
            if not isinstance(body.get("amount"), int) or body["amount"] <= 0:
                return error(400, "invalid_amount")
            charge = self._create(body)
            self._by_key[key] = charge
            return Response(200, dict(charge))

        if request.method == "GET" and request.path.startswith("/v1/charges/"):
            charge_id = request.path.rsplit("/", 1)[-1]
            for charge in self.charges:
                if charge["id"] == charge_id:
                    return Response(200, dict(charge))
            return error(404, "resource_missing", f"no such charge: {charge_id}")

        if request.method == "GET" and request.path == "/v1/charges":
            customer = request.query.get("customer")
            limit = int(request.query.get("limit", 10))
            items = [c for c in self.charges if c["customer"] == customer]
            start = 0
            cursor = request.query.get("cursor")
            if cursor is not None:
                ids = [c["id"] for c in items]
                if not cursor.startswith("cur_") or cursor[4:] not in ids:
                    return error(400, "invalid_cursor")
                start = ids.index(cursor[4:]) + 1
            page = items[start : start + limit]
            has_more = start + limit < len(items)
            return Response(
                200,
                {
                    "object": "list",
                    "data": [dict(c) for c in page],
                    "has_more": has_more,
                    "next_cursor": f"cur_{page[-1]['id']}" if has_more else None,
                },
            )

        return error(404, "not_found", f"{request.method} {request.path}")


class Recorder:
    """Stands in for time.sleep and records requested delays."""

    def __init__(self):
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def counter_keys(prefix: str = "key"):
    """Deterministic idempotency-key factory: key-1, key-2, ..."""
    numbers = itertools.count(1)
    return lambda: f"{prefix}-{next(numbers)}"


def expect_raises(exc_type, reason: str, fn, *args, **kwargs):
    """Like pytest.raises, but the failure message says *why* it should have raised."""
    try:
        result = fn(*args, **kwargs)
    except exc_type as exc:
        return exc
    except Exception as exc:
        pytest.fail(f"{reason}: expected {exc_type.__name__}, got {type(exc).__name__}: {exc}")
    pytest.fail(f"{reason}: expected {exc_type.__name__}, but the call returned {result!r}")
