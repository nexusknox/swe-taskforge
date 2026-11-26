from decimal import Decimal as D

import pytest

from pricing import OrderValidationError, price, validate_order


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


# --- AC1 ---------------------------------------------------------------------------------------


def test_multi_line_order():
    q = price(order(("19.99", 3, "toys"), ("0.99", 10, "food"), ("120.00", 1, "home"), tax_rate="0.0825", currency="EUR"))
    assert (q.currency, q.subtotal, q.tax, q.total) == ("EUR", D("189.87"), D("15.66"), D("205.53"))


def test_free_items_allowed():
    q = price(order(("0.00", 2, "promo"), ("5.00", 1, "food")))
    assert q.subtotal == D("5.00") and q.total == D("5.00")


# --- AC2 ---------------------------------------------------------------------------------------


def test_small_tax_tie_rounds_up():
    assert price(order(("2.50", 1, "food"), tax_rate="0.05")).tax == D("0.13")


def test_percent_discount_tie_rounds_up():
    coupon = {"code": "P15", "kind": "percent", "value": "15"}
    assert price(order(("10.10", 1, "food"), coupon=coupon)).discount == D("1.52")


@pytest.mark.parametrize(
    "items,tax_rate",
    [
        ((("12.50", 1, "a"),), "0.09"),
        ((("0.10", 7, "a"), ("0.20", 3, "b")), "0.15"),
        ((("99999.99", 999, "a"),), "0.0725"),
    ],
)
def test_components_add_up_exactly(items, tax_rate):
    coupon = {"code": "P7", "kind": "percent", "value": "7.5"}
    q = price(order(*items, tax_rate=tax_rate, coupon=coupon))
    assert q.subtotal - q.discount == q.taxable
    assert q.taxable + q.tax == q.total


def test_large_order_is_exact():
    q = price(order(("99999.99", 999, "bulk"), tax_rate="0.0725"))
    assert q.subtotal == D("99899990.01")
    assert q.tax == D("7242749.28")


# --- AC3 ---------------------------------------------------------------------------------------


def test_percent_coupon_with_tax():
    coupon = {"code": "Q", "kind": "percent", "value": "25"}
    q = price(order(("80.00", 1, "home"), tax_rate="0.10", coupon=coupon))
    assert (q.discount, q.taxable, q.tax, q.total) == (D("20.00"), D("60.00"), D("6.00"), D("66.00"))


def test_tax_is_computed_on_taxable_amount():
    coupon = {"code": "F", "kind": "fixed", "value": "3.33"}
    q = price(order(("47.21", 1, "x"), tax_rate="0.0875", coupon=coupon))
    assert q.taxable == D("43.88")
    assert q.tax == D("3.84")


# --- AC4 ---------------------------------------------------------------------------------------


def test_fixed_discount_never_exceeds_eligible_subtotal():
    coupon = {"code": "F50", "kind": "fixed", "value": "50.00", "categories": ["books"]}
    q = price(order(("12.00", 1, "books"), ("30.00", 1, "food"), coupon=coupon))
    assert q.discount == D("12.00") and q.total == D("30.00")


def test_cap_not_reached_gives_full_percentage():
    coupon = {"code": "P10", "kind": "percent", "value": "10", "max_discount": "100.00"}
    assert price(order(("200.00", 1, "x"), coupon=coupon)).discount == D("20.00")


def test_full_percentage_coupon_with_cap():
    coupon = {"code": "FREE", "kind": "percent", "value": "100", "max_discount": "25.00"}
    q = price(order(("40.00", 1, "x"), tax_rate="0.10", coupon=coupon))
    assert (q.discount, q.tax, q.total) == (D("25.00"), D("1.50"), D("16.50"))


# --- AC5 ---------------------------------------------------------------------------------------


def test_minimum_subtotal_exactly_met_applies():
    coupon = {"code": "MIN", "kind": "fixed", "value": "5.00", "min_subtotal": "50.00"}
    assert price(order(("25.00", 2, "x"), coupon=coupon)).discount == D("5.00")


def test_minimum_uses_whole_order_subtotal():
    coupon = {"code": "MIN", "kind": "percent", "value": "10", "min_subtotal": "50.00", "categories": ["books"]}
    q = price(order(("10.00", 1, "books"), ("45.00", 1, "food"), coupon=coupon))
    assert q.discount == D("1.00")


def test_coupon_without_eligible_items_gives_nothing():
    coupon = {"code": "BOOKS", "kind": "fixed", "value": "5.00", "categories": ["books"]}
    assert price(order(("10.00", 1, "food"), coupon=coupon)).discount == D("0.00")


# --- AC6 ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("quantity", [True, False, None, 1.5])
def test_non_integer_quantities_rejected(quantity):
    assert "items[0].quantity" in rejected(order(("1.00", quantity, "x")), f"quantity {quantity!r} must be rejected").paths


@pytest.mark.parametrize("quantity", [1, 999])
def test_quantity_boundaries_accepted(quantity):
    assert price(order(("1.00", quantity, "x"))).subtotal == D(quantity).quantize(D("0.01"))


def test_bad_quantity_reported_alongside_other_errors():
    payload = order(("1.00", 0, "x"), ("abc", 2, "y"))
    assert rejected(payload).paths == {"items[0].quantity", "items[1].unit_price"}


# --- AC7 ---------------------------------------------------------------------------------------


def test_empty_items_rejected():
    assert rejected({"currency": "USD", "tax_rate": "0", "items": []}).paths == {"items"}


@pytest.mark.parametrize("unit_price", ["-1.00", "1.001", "NaN", "Infinity", "", "1e3x", None])
def test_bad_prices_rejected(unit_price):
    assert "items[0].unit_price" in rejected(order((unit_price, 1, "x"))).paths


@pytest.mark.parametrize("rate,ok", [("0", True), ("0.25", True), ("0.0825", True), ("-0.01", False), ("0.26", False), ("0.08251", False)])
def test_tax_rate_bounds(rate, ok):
    payload = order(("1.00", 1, "x"), tax_rate=rate)
    if ok:
        assert validate_order(payload).tax_rate == D(rate)
    else:
        assert rejected(payload).paths == {"tax_rate"}


@pytest.mark.parametrize(
    "coupon,path",
    [
        ({"code": "X", "kind": "bogo", "value": "1"}, "coupon.kind"),
        ({"code": "X", "kind": "percent", "value": "150"}, "coupon.value"),
        ({"code": "X", "kind": "fixed", "value": "0"}, "coupon.value"),
        ({"code": "", "kind": "fixed", "value": "1.00"}, "coupon.code"),
        ({"code": "X", "kind": "fixed", "value": "1.00", "categories": []}, "coupon.categories"),
    ],
)
def test_invalid_coupons_rejected(coupon, path):
    assert path in rejected(order(("10.00", 1, "x"), coupon=coupon)).paths


def test_non_object_payload_rejected():
    assert rejected(["not", "an", "order"]).paths == {""}
