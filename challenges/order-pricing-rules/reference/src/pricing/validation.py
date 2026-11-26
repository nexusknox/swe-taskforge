"""Validate a raw order payload (as received from the storefront) into an Order."""

from __future__ import annotations

import re
from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from typing import Any

from .models import Coupon, FieldError, LineItem, Order, OrderValidationError

MAX_QUANTITY = 999
MAX_TAX_RATE = Decimal("0.25")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


def _decimal(
    value: Any,
    path: str,
    errors: list[FieldError],
    *,
    places: int = 2,
    minimum: Decimal = Decimal("0"),
    maximum: Decimal | None = None,
    strictly_positive: bool = False,
) -> Decimal | None:
    if not isinstance(value, str):
        errors.append(FieldError(path, 'must be a decimal string such as "12.50"'))
        return None
    try:
        number = Decimal(value.strip())
    except InvalidOperation:
        errors.append(FieldError(path, "is not a valid decimal"))
        return None
    if not number.is_finite():
        errors.append(FieldError(path, "must be a finite number"))
        return None
    exponent = number.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -places:
        errors.append(FieldError(path, f"must have at most {places} decimal places"))
        return None
    if number < minimum or (strictly_positive and number == 0):
        errors.append(FieldError(path, f"must be {'>' if strictly_positive else '>='} {minimum}"))
        return None
    if maximum is not None and number > maximum:
        errors.append(FieldError(path, f"must be <= {maximum}"))
        return None
    return number


def _text(value: Any, path: str, errors: list[FieldError]) -> str | None:
    if not isinstance(value, str) or not value.strip():
        errors.append(FieldError(path, "is required"))
        return None
    return value.strip()


def _item(raw: Any, path: str, errors: list[FieldError]) -> LineItem | None:
    if not isinstance(raw, Mapping):
        errors.append(FieldError(path, "must be an object"))
        return None
    before = len(errors)
    sku = _text(raw.get("sku"), f"{path}.sku", errors)
    price = _decimal(raw.get("unit_price"), f"{path}.unit_price", errors)
    quantity = raw.get("quantity")
    # bool is a subclass of int: True must not be accepted as a quantity of 1.
    if isinstance(quantity, bool) or not isinstance(quantity, int) or not 1 <= quantity <= MAX_QUANTITY:
        errors.append(FieldError(f"{path}.quantity", f"quantity must be an integer from 1 to {MAX_QUANTITY}"))
    category = _text(raw.get("category"), f"{path}.category", errors)
    if len(errors) != before:
        return None
    return LineItem(sku=sku, unit_price=price, quantity=quantity, category=category)  # type: ignore[arg-type]


def _coupon(raw: Any, errors: list[FieldError]) -> Coupon | None:
    if not isinstance(raw, Mapping):
        errors.append(FieldError("coupon", "must be an object"))
        return None
    before = len(errors)
    code = _text(raw.get("code"), "coupon.code", errors)
    kind = raw.get("kind")
    if kind not in ("percent", "fixed"):
        errors.append(FieldError("coupon.kind", 'must be "percent" or "fixed"'))
    value = _decimal(
        raw.get("value"),
        "coupon.value",
        errors,
        strictly_positive=True,
        maximum=Decimal("100") if kind == "percent" else None,
    )
    min_subtotal = _decimal(raw.get("min_subtotal", "0"), "coupon.min_subtotal", errors)
    max_discount = None
    if raw.get("max_discount") is not None:
        max_discount = _decimal(raw["max_discount"], "coupon.max_discount", errors)
    categories = None
    if raw.get("categories") is not None:
        cats = raw["categories"]
        if not isinstance(cats, list) or not cats or not all(isinstance(c, str) and c.strip() for c in cats):
            errors.append(FieldError("coupon.categories", "must be a non-empty list of category names"))
        else:
            categories = frozenset(c.strip() for c in cats)
    if len(errors) != before:
        return None
    return Coupon(
        code=code,  # type: ignore[arg-type]
        kind=kind,  # type: ignore[arg-type]
        value=value,  # type: ignore[arg-type]
        min_subtotal=min_subtotal,  # type: ignore[arg-type]
        max_discount=max_discount,
        categories=categories,
    )


def validate_order(payload: Any) -> Order:
    """Return a validated Order or raise OrderValidationError listing *every* problem."""
    if not isinstance(payload, Mapping):
        raise OrderValidationError([FieldError("", "order must be an object")])
    errors: list[FieldError] = []

    currency = payload.get("currency")
    if not isinstance(currency, str) or not CURRENCY_RE.match(currency):
        errors.append(FieldError("currency", "must be a 3-letter upper-case ISO 4217 code"))
    tax_rate = _decimal(payload.get("tax_rate"), "tax_rate", errors, places=4, maximum=MAX_TAX_RATE)

    items: list[LineItem] = []
    raw_items = payload.get("items")
    if not isinstance(raw_items, list) or not raw_items:
        errors.append(FieldError("items", "must be a non-empty list"))
    else:
        for index, raw in enumerate(raw_items):
            item = _item(raw, f"items[{index}]", errors)
            if item is not None:
                items.append(item)

    coupon = _coupon(payload["coupon"], errors) if payload.get("coupon") is not None else None

    if errors:
        raise OrderValidationError(errors)
    return Order(currency=currency, items=tuple(items), tax_rate=tax_rate, coupon=coupon)  # type: ignore[arg-type]
