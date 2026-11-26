import pytest
from payfake import API_KEY, FakePaymentsAPI, Recorder, counter_keys, error, expect_raises

from payclient import ApiError, Charge, PaymentsClient, TransportTimeout


def make(api=None, **kwargs):
    api = api or FakePaymentsAPI()
    sleep = Recorder()
    client = PaymentsClient(api, api_key=API_KEY, sleep=sleep, key_factory=counter_keys(), **kwargs)
    return api, client, sleep


CHARGE = dict(amount_minor=1999, currency="usd", customer_id="cus_1")


# --- AC1: charges are created and fetched correctly ---------------------------------


def test_create_charge_sends_request_and_parses_response():
    api, client, _ = make()
    charge = client.create_charge(**CHARGE)
    assert charge == Charge(id="ch_0001", amount_minor=1999, currency="USD", customer_id="cus_1", status="succeeded")
    (req,) = api.requests
    assert (req.method, req.path) == ("POST", "/v1/charges")
    assert req.json == {"amount": 1999, "currency": "usd", "customer": "cus_1"}
    assert req.header("Authorization") == f"Bearer {API_KEY}"


def test_get_charge():
    api, client, _ = make()
    (charge_id,) = api.seed("cus_2", 1, amount=500)
    assert client.get_charge(charge_id) == Charge(charge_id, 500, "USD", "cus_2", "succeeded")


# --- AC2: inputs are validated before any request ------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"amount_minor": 0},
        {"amount_minor": -5},
        {"amount_minor": 10.5},
        {"amount_minor": True},
        {"currency": "US"},
        {"currency": "U$D"},
        {"customer_id": ""},
    ],
)
def test_invalid_input_rejected_before_any_request(overrides):
    api, client, _ = make()
    expect_raises(ValueError, f"invalid input {overrides}", client.create_charge, **{**CHARGE, **overrides})
    assert api.requests == [], "nothing may be sent for invalid input"


# --- AC3: retries are safe (idempotency) -------------------------------------------------


def test_retry_reuses_the_same_idempotency_key():
    api, client, _ = make()
    api.script("POST", "/v1/charges", error(503, "service_unavailable"))
    client.create_charge(**CHARGE)
    keys = [r.header("Idempotency-Key") for r in api.requests_to("POST", "/v1/charges")]
    assert len(keys) == 2
    assert keys[0] is not None and keys[0] == keys[1], (
        f"every retry of one charge must send the same Idempotency-Key, got {keys}"
    )


# --- AC4: only transient failures are retried ---------------------------------------------


def test_card_declined_is_not_retried():
    api, client, _ = make()
    api.script("POST", "/v1/charges", error(402, "card_declined", "Your card was declined."))
    exc = expect_raises(ApiError, "a 402 card_declined must not be retried", client.create_charge, **CHARGE)
    assert (exc.status, exc.code) == (402, "card_declined")
    assert len(api.requests_to("POST", "/v1/charges")) == 1


def test_transient_failures_are_retried():
    api, client, _ = make()
    api.script("POST", "/v1/charges", TransportTimeout("read timeout"), error(502, "bad_gateway"))
    assert client.create_charge(**CHARGE).status == "succeeded"
    assert len(api.requests_to("POST", "/v1/charges")) == 3


# --- AC5: backoff honours Retry-After ---------------------------------------------------------


def test_retry_after_header_is_honoured():
    api, client, sleep = make()
    api.script("POST", "/v1/charges", error(503, "service_unavailable", headers={"Retry-After": "3"}))
    client.create_charge(**CHARGE)
    assert sleep.calls == [3.0], f"must wait exactly the Retry-After value (3s), slept {sleep.calls}"


# --- AC6: pagination ---------------------------------------------------------------------------


def test_lists_every_charge_across_pages():
    api, client, _ = make()
    ids = api.seed("cus_9", 5)
    got = [c.id for c in client.list_charges("cus_9", page_size=2)]
    assert got == ids, f"list_charges must return every charge in order: expected {ids}, got {got}"
