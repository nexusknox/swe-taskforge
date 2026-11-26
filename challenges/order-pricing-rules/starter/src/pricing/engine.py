"""Checkout pricing: subtotal, coupon discount, tax and total."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from .models import Order, Quote
from .validation import validate_order


def _money(value: float) -> Decimal:
    return Decimal(f"{value:.2f}")


def _discount(order: Order, subtotal: float) -> float:
    coupon = order.coupon
    if coupon is None or subtotal < float(coupon.min_subtotal):
        return 0.0
    eligible = sum(float(i.unit_price) * i.quantity for i in order.items if coupon.applies_to(i))
    if coupon.kind == "percent":
        return eligible * float(coupon.value) / 100
    return min(float(coupon.value), eligible)


def quote(order: Order) -> Quote:
    subtotal = sum(float(i.unit_price) * i.quantity for i in order.items)
    discount = _discount(order, subtotal)
    tax = subtotal * float(order.tax_rate)
    total = subtotal + tax - discount
    return Quote(
        currency=order.currency,
        subtotal=_money(subtotal),
        discount=_money(discount),
        taxable=_money(subtotal - discount),
        tax=_money(tax),
        total=_money(total),
    )


def price(payload: Mapping[str, Any]) -> Quote:
    """Validate a raw order payload and price it."""
    return quote(validate_order(payload))
