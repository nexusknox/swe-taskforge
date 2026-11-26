from decimal import Decimal as D

import pytest

from pricing import OrderValidationError, price


def order(*items, tax_rate="0", coupon=None, currency="USD"):
    payload = {
        "currency": currency,
        "tax_rate": tax_rate,
        "items": [
            {"sku": f"SKU-{i}", "unit_price": p, "quantity": q, "category": c} for i, (p, q, c) in enumerate(items)
        ],
    }
    if coupon is not None:
        payload["coupon"] = coupon
    return payload


def rejected(payload, reason="order should have been rejected"):
    try:
        quote = price(payload)
    except OrderValidationError as exc:
        return exc
    pytest.fail(f"{reason}; it was accepted and priced at {quote.total}")


# --- AC1: valid orders produce a correct quote ----------------------------------------


def test_basic_quote():
    q = price(order(("10.00", 2, "books"), ("5.50", 1, "food"), tax_rate="0.08"))
    assert (q.currency, q.subtotal, q.discount, q.taxable, q.tax, q.total) == (
        "USD", D("25.50"), D("0.00"), D("25.50"), D("2.04"), D("27.54"),
    )


def test_amounts_are_two_place_decimals():
    q = price(order(("3.00", 3, "toys"), tax_rate="0.10"))
    for name in ("subtotal", "discount", "taxable", "tax", "total"):
        value = getattr(q, name)
        assert isinstance(value, D), f"{name} must be a Decimal, got {type(value).__name__}"
        assert value.as_tuple().exponent == -2, f"{name} must be quantised to cents, got {value!r}"


# --- AC2: exact decimal arithmetic with half-up rounding ----------------------------------


def test_tax_rounds_half_up():
    q = price(order(("12.50", 1, "books"), tax_rate="0.09"))
    assert q.tax == D("1.13"), f"tax must round half-up: 12.50 x 9% = 1.125 -> 1.13, got {q.tax}"
    assert q.total == D("13.63")


# --- AC3: discounts are applied before tax ---------------------------------------------------


def test_tax_applies_after_discount():
    coupon = {"code": "TWENTY", "kind": "fixed", "value": "20.00"}
    q = price(order(("100.00", 1, "home"), tax_rate="0.10", coupon=coupon))
    assert q.discount == D("20.00")
    assert q.tax == D("8.00"), f"tax must be charged on the amount after the discount (80.00), got {q.tax}"
    assert q.total == D("88.00")


# --- AC4: discount limits ----------------------------------------------------------------------


def test_percent_discount_respects_max_discount():
    coupon = {"code": "HALF", "kind": "percent", "value": "50", "max_discount": "30.00"}
    q = price(order(("200.00", 1, "home"), coupon=coupon))
    assert q.discount == D("30.00"), f"percent discount must be capped at max_discount (30.00), got {q.discount}"


# --- AC5: coupon eligibility ---------------------------------------------------------------------


def test_category_restricted_coupon():
    coupon = {"code": "BOOKS10", "kind": "percent", "value": "10", "categories": ["books"]}
    q = price(order(("40.00", 1, "books"), ("60.00", 1, "food"), coupon=coupon))
    assert q.discount == D("4.00")
    assert q.total == D("96.00")


def test_minimum_subtotal_not_met():
    coupon = {"code": "BIG", "kind": "fixed", "value": "5.00", "min_subtotal": "50.00"}
    q = price(order(("40.00", 1, "books"), coupon=coupon))
    assert q.discount == D("0.00") and q.total == D("40.00")


# --- AC6: quantity validation ---------------------------------------------------------------------


@pytest.mark.parametrize("quantity", [0, -1, True, 2.0, "3", 1000])
def test_quantity_must_be_integer_from_1_to_999(quantity):
    exc = rejected(order(("1.00", quantity, "misc")), f"quantity {quantity!r} must be rejected")
    assert "items[0].quantity" in exc.paths, f"quantity {quantity!r} must be rejected at items[0].quantity"


# --- AC7: other validation, all errors reported together ----------------------------------------


def test_all_errors_reported_with_paths():
    payload = {
        "currency": "usd",
        "tax_rate": "0.5",
        "items": [
            {"sku": "A", "unit_price": 12.5, "quantity": 1, "category": "x"},
            {"sku": "B", "unit_price": "1.999", "quantity": 1, "category": "x"},
        ],
    }
    exc = rejected(payload)
    assert exc.paths == {"currency", "tax_rate", "items[0].unit_price", "items[1].unit_price"}
