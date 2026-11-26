"""Client for the Payments API (v1)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable, Iterator
from typing import Any

from .errors import ApiError, PaymentsError, RetriesExhausted
from .models import Charge
from .transport import Request, Response, Transport, TransportError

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
        # One key per *logical* operation, generated once and reused by every
        # retry, so the server can deduplicate a charge whose response was lost.
        key = idempotency_key if idempotency_key is not None else self._key_factory()
        data = self._request("POST", "/v1/charges", body=body, idempotency_key=key)
        return Charge.from_api(data)

    def get_charge(self, charge_id: str) -> Charge:
        return Charge.from_api(self._request("GET", f"/v1/charges/{charge_id}"))

    def list_charges(self, customer_id: str, *, page_size: int = 100) -> Iterator[Charge]:
        query: dict[str, Any] = {"customer": customer_id, "limit": page_size}
        cursor: str | None = None
        while True:
            params = dict(query) if cursor is None else {**query, "cursor": cursor}
            page = self._request("GET", "/v1/charges", query=params)
            for item in page["data"]:
                yield Charge.from_api(item)
            if not page.get("has_more"):
                return
            cursor = page.get("next_cursor")
            if not cursor:
                raise PaymentsError("API returned has_more=true without a next_cursor")

    # -- internals ----------------------------------------------------------------
    def _delay(self, attempt: int, response: Response | None) -> float:
        if response is not None:
            retry_after = response.header("Retry-After")
            if retry_after is not None and retry_after.strip().isdigit():
                return min(float(retry_after.strip()), self._max_retry_after)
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
        headers = {"Authorization": f"Bearer {self._api_key}", "Accept": "application/json"}
        if idempotency_key is not None:
            headers["Idempotency-Key"] = idempotency_key
        request = Request(method=method, path=path, headers=headers, query=dict(query or {}), json=body)

        last_error: Exception | None = None
        for attempt in range(1, self._max_attempts + 1):
            response: Response | None = None
            try:
                response = self._transport.send(request)
            except TransportError as exc:
                last_error = exc
            else:
                if response.ok:
                    return response.body or {}
                error = ApiError.from_response(response)
                if response.status not in RETRYABLE_STATUS:
                    raise error  # client errors are permanent: retrying cannot help
                last_error = error
            if attempt < self._max_attempts:
                self._sleep(self._delay(attempt, response))
        raise RetriesExhausted(self._max_attempts, last_error)
