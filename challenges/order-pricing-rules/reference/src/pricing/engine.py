"""Checkout pricing: subtotal, coupon discount, tax and total."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from .models import Order, Quote
from .validation import validate_order

CENT = Decimal("0.01")
ZERO = Decimal("0")


def _round(amount: Decimal) -> Decimal:
    """Commercial rounding to cents. Never use float or round() for money."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _discount(order: Order, subtotal: Decimal) -> Decimal:
    coupon = order.coupon
    if coupon is None or subtotal < coupon.min_subtotal:
        return _round(ZERO)  # always a cents-quantised amount, even when zero
    eligible = sum((i.line_total for i in order.items if coupon.applies_to(i)), ZERO)
    if coupon.kind == "percent":
        amount = eligible * coupon.value / Decimal(100)
        if coupon.max_discount is not None:
            amount = min(amount, coupon.max_discount)
    else:
        amount = coupon.value
    # A discount can never exceed what it applies to.
    return _round(min(amount, eligible))


def quote(order: Order) -> Quote:
    subtotal = sum((i.line_total for i in order.items), ZERO)  # exact: prices have <= 2 places
    discount = _discount(order, subtotal)
    taxable = subtotal - discount  # tax is charged on what the customer actually pays
    tax = _round(taxable * order.tax_rate)
    total = taxable + tax  # components add up exactly
    return Quote(
        currency=order.currency,
        subtotal=_round(subtotal),
        discount=discount,
        taxable=_round(taxable),
        tax=tax,
        total=_round(total),
    )


def price(payload: Mapping[str, Any]) -> Quote:
    """Validate a raw order payload and price it."""
    return quote(validate_order(payload))
