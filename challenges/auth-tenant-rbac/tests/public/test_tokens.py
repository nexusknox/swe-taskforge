import pytest
from docvault_testkit import NOW, SECRET, Clock, claims, expect_raises, make_token, token

from docvault import AuthenticationError, DocumentService, issue_token, verify_token


@pytest.fixture
def service():
    return DocumentService(SECRET, Clock())


# --- AC1: valid tokens authenticate; malformed tokens are rejected -----------


def test_valid_token_authenticates(service):
    principal = service.authenticate(token(sub="alice", tenant="acme", role="editor"))
    assert (principal.user_id, principal.tenant_id, principal.role) == ("alice", "acme", "editor")


def test_issue_token_round_trip():
    tok = issue_token(SECRET, sub="bob", tenant="acme", role="viewer", issued_at=NOW, ttl_seconds=600)
    got = verify_token(SECRET, tok, now=NOW + 1)
    assert got["sub"] == "bob" and got["exp"] == NOW + 600


@pytest.mark.parametrize("bad", ["", "no-dot-at-all", "a.b.c", "!!!.sig"])
def test_malformed_tokens_rejected(service, bad):
    expect_raises(AuthenticationError, f"malformed token {bad!r} must be rejected", service.authenticate, bad)


# --- AC2: signatures are verified strictly --------------------------------------


def test_rejects_tampered_payload(service):
    original = token(role="viewer")
    _, sig = original.split(".")
    forged_payload = make_token(claims(role="admin")).split(".")[0]
    expect_raises(
        AuthenticationError, "payload changed after signing", service.authenticate, f"{forged_payload}.{sig}"
    )


def test_rejects_truncated_signature(service):
    payload, sig = token().split(".")
    expect_raises(
        AuthenticationError,
        "token with a truncated signature must be rejected",
        service.authenticate,
        f"{payload}.{sig[:8]}",
    )


# --- AC3: expiry is enforced ----------------------------------------------------


def test_expired_token_rejected(service):
    expect_raises(AuthenticationError, "expired token", service.authenticate, token(exp=NOW - 1))


def test_token_rejected_at_exact_expiry(service):
    expect_raises(
        AuthenticationError,
        "token must be rejected at its exact expiry (valid only while now < exp)",
        service.authenticate,
        token(exp=NOW),
    )
