from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Charge:
    id: str
    amount_minor: int
    currency: str
    customer_id: str
    status: str

    @classmethod
    def from_api(cls, data: dict[str, Any]) -> Charge:
        """Build from an API object. Unknown fields are ignored (the API adds fields over time)."""
        return cls(
            id=str(data["id"]),
            amount_minor=int(data["amount"]),
            currency=str(data["currency"]).upper(),
            customer_id=str(data["customer"]),
            status=str(data["status"]),
        )
