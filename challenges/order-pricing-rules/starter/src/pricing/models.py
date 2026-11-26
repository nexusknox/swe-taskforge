from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class LineItem:
    sku: str
    unit_price: Decimal
    quantity: int
    category: str

    @property
    def line_total(self) -> Decimal:
        return self.unit_price * self.quantity


@dataclass(frozen=True)
class Coupon:
    code: str
    kind: str  # "percent" | "fixed"
    value: Decimal  # percent: 0-100; fixed: amount in currency units
    min_subtotal: Decimal = Decimal("0")
    max_discount: Decimal | None = None
    categories: frozenset[str] | None = None  # None = every category

    def applies_to(self, item: LineItem) -> bool:
        return self.categories is None or item.category in self.categories


@dataclass(frozen=True)
class Order:
    currency: str
    items: tuple[LineItem, ...]
    tax_rate: Decimal
    coupon: Coupon | None = None


@dataclass(frozen=True)
class Quote:
    currency: str
    subtotal: Decimal
    discount: Decimal
    taxable: Decimal
    tax: Decimal
    total: Decimal


@dataclass(frozen=True)
class FieldError:
    path: str
    message: str


class OrderValidationError(ValueError):
    def __init__(self, errors: list[FieldError]):
        self.errors = list(errors)
        super().__init__("; ".join(f"{e.path}: {e.message}" for e in self.errors))

    @property
    def paths(self) -> set[str]:
        return {e.path for e in self.errors}
