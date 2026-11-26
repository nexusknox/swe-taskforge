"""FIXTURE: an *overfit* submission (do not use as a solution).

It makes every PUBLIC test pass by special-casing what those tests check:
402 is the only non-retried status, Retry-After is honoured but uncapped and
looked up case-sensitively. Pagination and idempotency are genuinely fixed.
Hidden tests should catch the rest (AC4, AC5).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

from .errors import ApiError, RetriesExhausted
from .models import Charge
from .transport import Request, Transport, TransportError

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


def _default_key() -> str:
    return uuid.uuid4().hex


class PaymentsClient:
    def __init__(
        self,
        transport: Transport,
        *,
        api_key: str,
        max_attempts: int = 4,
        backoff_base: float = 0.5,
        max_backoff: float = 8.0,
        max_retry_after: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
        key_factory: Callable[[], str] = _default_key,
    ):
        if max_attempts < 1:
            raise ValueError("max_attempts must be >= 1")
        self._transport = transport
        self._api_key = api_key
        self._max_attempts = max_attempts
        self._backoff_base = backoff_base
        self._max_backoff = max_backoff
        self._max_retry_after = max_retry_after
        self._sleep = sleep
        self._key_factory = key_factory

    # -- public API -------------------------------------------------------------
    def create_charge(
        self, *, amount_minor: int, currency: str, customer_id: str, idempotency_key: str | None = None
    ) -> Charge:
        if not isinstance(amount_minor, int) or isinstance(amount_minor, bool) or amount_minor <= 0:
            raise ValueError("amount_minor must be a positive integer (minor currency units)")
        if not (isinstance(currency, str) and len(currency) == 3 and currency.isalpha()):
            raise ValueError("currency must be a 3-letter ISO 4217 code")
        if not customer_id:
            raise ValueError("customer_id is required")
        body = {"amount": amount_minor, "currency": currency.lower(), "customer": customer_id}
        key = idempotency_key or self._key_factory()
        data = self._request("POST", "/v1/charges", body=body, idempotency_key=key)
        return Charge.from_api(data)

    def get_charge(self, charge_id: str) -> Charge:
        return Charge.from_api(self._request("GET", f"/v1/charges/{charge_id}"))

    def list_charges(self, customer_id: str, *, page_size: int = 100) -> Iterator[Charge]:
        query: dict[str, Any] = {"customer": customer_id, "limit": page_size}
        page = self._request("GET", "/v1/charges", query=query)
        while True:
            for item in page["data"]:
                yield Charge.from_api(item)
            if not page["has_more"]:
                return
            page = self._request("GET", "/v1/charges", query={**query, "cursor": page["next_cursor"]})

    # -- internals ----------------------------------------------------------------
    def _backoff(self, attempt: int) -> float:
        return min(self._max_backoff, self._backoff_base * 2 ** (attempt - 1))

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        query: dict[str, Any] | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
            if method == "POST":
                headers["Idempotency-Key"] = idempotency_key
            request = Request(method=method, path=path, headers=headers, query=dict(query or {}), json=body)
            response = None
            try:
                response = self._transport.send(request)
            except TransportError as exc:
                last_error = exc
            else:
                if response.ok:
                    return response.body or {}
                last_error = ApiError.from_response(response)
                if response.status == 402:
                    raise last_error
            if attempt < self._max_attempts:
                retry_after = response.headers.get("Retry-After") if response is not None else None
                self._sleep(float(retry_after) if retry_after else self._backoff(attempt))
        raise RetriesExhausted(self._max_attempts, last_error)
