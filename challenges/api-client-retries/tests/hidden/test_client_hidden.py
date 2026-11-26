import pytest
from payfake import API_KEY, COMMIT_THEN_TIMEOUT, FakePaymentsAPI, Recorder, counter_keys, error, expect_raises

from payclient import ApiError, ConnectionFailed, PaymentsClient, RetriesExhausted, TransportTimeout


def make(api=None, **kwargs):
    api = api or FakePaymentsAPI()
    sleep = Recorder()
    client = PaymentsClient(api, api_key=API_KEY, sleep=sleep, key_factory=counter_keys(), **kwargs)
    return api, client, sleep


CHARGE = dict(amount_minor=2500, currency="EUR", customer_id="cus_7")


def posts(api):
    return api.requests_to("POST", "/v1/charges")


# --- AC1 -------------------------------------------------------------------------------------


def test_bearer_key_sent_on_every_request():
    api, client, _ = make()
    api.seed("cus_7", 3)
    list(client.list_charges("cus_7", page_size=2))
    client.create_charge(**CHARGE)
    assert api.requests and all(r.header("Authorization") == f"Bearer {API_KEY}" for r in api.requests)


def test_currency_normalised_and_unknown_fields_ignored():
    _, client, _ = make()
    charge = client.create_charge(**CHARGE)
    assert charge.currency == "EUR" and charge.amount_minor == 2500


# --- AC2 -------------------------------------------------------------------------------------


@pytest.mark.parametrize("currency", ["eur", "EUR", "Eur"])
def test_currency_case_insensitive_input(currency):
    api, client, _ = make()
    client.create_charge(**{**CHARGE, "currency": currency})
    assert posts(api)[0].json["currency"] == "eur"


# --- AC3 -------------------------------------------------------------------------------------


def test_lost_response_creates_exactly_one_charge():
    api, client, _ = make()
    api.script("POST", "/v1/charges", COMMIT_THEN_TIMEOUT)
    charge = client.create_charge(**CHARGE)
    assert len(api.charges) == 1, (
        f"a retried charge must not be created twice; server holds {len(api.charges)} charges"
    )
    assert charge.id == api.charges[0]["id"]


def test_caller_supplied_key_is_used_verbatim():
    api, client, _ = make()
    api.script("POST", "/v1/charges", TransportTimeout("t"))
    client.create_charge(**CHARGE, idempotency_key="order-42")
    assert [r.header("Idempotency-Key") for r in posts(api)] == ["order-42", "order-42"]


def test_separate_charges_use_distinct_keys():
    api, client, _ = make()
    client.create_charge(**CHARGE)
    client.create_charge(**CHARGE)
    first, second = (r.header("Idempotency-Key") for r in posts(api))
    assert first != second and len(api.charges) == 2


# --- AC4 -------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status,code", [(400, "invalid_request"), (401, "unauthorized"), (404, "resource_missing"), (409, "conflict"), (422, "unprocessable")]
)
def test_client_errors_raise_immediately(status, code):
    api, client, sleep = make()
    api.script("POST", "/v1/charges", error(status, code))
    exc = expect_raises(ApiError, f"HTTP {status} must not be retried", client.create_charge, **CHARGE)
    assert (exc.status, exc.code) == (status, code)
    assert len(posts(api)) == 1 and sleep.calls == []


def test_missing_charge_is_a_404_api_error():
    _, client, _ = make()
    exc = expect_raises(ApiError, "GET of a missing charge must raise ApiError(404)", client.get_charge, "ch_nope")
    assert exc.status == 404


def test_exhaustion_raises_retries_exhausted():
    api, client, _ = make()
    api.script("POST", "/v1/charges", *[error(503, "service_unavailable")] * 4)
    exc = expect_raises(RetriesExhausted, "four 503s", client.create_charge, **CHARGE)
    assert exc.attempts == 4 and isinstance(exc.last_error, ApiError) and exc.last_error.status == 503
    assert len(posts(api)) == 4 and api.charges == []


def test_connection_failures_exhausted():
    api, client, _ = make()
    api.script("POST", "/v1/charges", *[ConnectionFailed("refused")] * 4)
    exc = expect_raises(RetriesExhausted, "four connection failures", client.create_charge, **CHARGE)
    assert isinstance(exc.last_error, ConnectionFailed)


def test_safe_reads_are_retried():
    api, client, _ = make()
    (charge_id,) = api.seed("cus_1", 1)
    api.script("GET", f"/v1/charges/{charge_id}", TransportTimeout("t"), error(500, "internal"))
    assert client.get_charge(charge_id).id == charge_id


# --- AC5 -------------------------------------------------------------------------------------


def test_retry_after_is_capped():
    api, client, sleep = make()
    api.script("POST", "/v1/charges", error(429, "rate_limited", headers={"Retry-After": "120"}))
    client.create_charge(**CHARGE)
    assert sleep.calls == [30.0], f"Retry-After must be capped at max_retry_after, slept {sleep.calls}"


def test_retry_after_header_name_is_case_insensitive():
    api, client, sleep = make()
    api.script("POST", "/v1/charges", error(503, "unavailable", headers={"retry-after": "2"}))
    client.create_charge(**CHARGE)
    assert sleep.calls == [2.0]


def test_unparseable_retry_after_falls_back_to_backoff():
    api, client, sleep = make()
    api.script("POST", "/v1/charges", error(503, "unavailable", headers={"Retry-After": "soon"}))
    client.create_charge(**CHARGE)
    assert sleep.calls == [0.5]


def test_exponential_backoff_without_retry_after():
    api, client, sleep = make()
    api.script("POST", "/v1/charges", *[error(503, "unavailable")] * 3)
    client.create_charge(**CHARGE)
    assert sleep.calls == [0.5, 1.0, 2.0]


def test_backoff_is_capped_and_no_sleep_after_last_attempt():
    api, client, sleep = make(backoff_base=4.0, max_backoff=6.0)
    api.script("POST", "/v1/charges", *[error(503, "unavailable")] * 4)
    expect_raises(RetriesExhausted, "four 503s", client.create_charge, **CHARGE)
    assert sleep.calls == [4.0, 6.0, 6.0]


# --- AC6 -------------------------------------------------------------------------------------


def test_single_page_listing():
    api, client, _ = make()
    ids = api.seed("cus_9", 3)
    assert [c.id for c in client.list_charges("cus_9", page_size=10)] == ids


def test_empty_listing():
    _, client, _ = make()
    assert list(client.list_charges("cus_none")) == []


def test_exactly_full_last_page():
    api, client, _ = make()
    ids = api.seed("cus_9", 4)
    assert [c.id for c in client.list_charges("cus_9", page_size=2)] == ids


def test_page_fetch_retried_without_duplicates():
    api, client, _ = make()
    ids = api.seed("cus_9", 5)
    api.script("GET", "/v1/charges", error(503, "unavailable"))
    assert [c.id for c in client.list_charges("cus_9", page_size=2)] == ids


def test_only_requested_customer_is_listed():
    api, client, _ = make()
    mine = api.seed("cus_a", 2)
    api.seed("cus_b", 2)
    assert [c.id for c in client.list_charges("cus_a", page_size=1)] == mine
