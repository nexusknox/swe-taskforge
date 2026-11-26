import pytest
from docvault_testkit import NOW, SECRET, Clock, b64, claims, expect_raises, make_token, sign, token

from docvault import AuthenticationError, DocumentService


@pytest.fixture
def service():
    return DocumentService(SECRET, Clock())


# --- AC1 -------------------------------------------------------------------------


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2, 3]", b"\xff\xfe"])
def test_correctly_signed_garbage_rejected(service, raw):
    payload = b64(raw)
    expect_raises(AuthenticationError, "signed but malformed payload", service.authenticate, f"{payload}.{sign(payload)}")


# --- AC2 -------------------------------------------------------------------------


def test_rejects_empty_signature(service):
    payload = token().split(".")[0]
    expect_raises(AuthenticationError, "empty signature must be rejected", service.authenticate, f"{payload}.")


def test_rejects_signature_from_another_secret(service):
    expect_raises(
        AuthenticationError, "token signed with a different key", service.authenticate,
        make_token(claims(), secret=b"attacker-key"),
    )


@pytest.mark.parametrize("bad", ["pä yload.c2ln", "cGF5bG9hZA.sïg"])
def test_non_ascii_tokens_rejected_cleanly(service, bad):
    expect_raises(AuthenticationError, "non-ASCII token must raise AuthenticationError", service.authenticate, bad)


# --- AC3 -------------------------------------------------------------------------


def test_token_without_expiry_rejected(service):
    c = claims()
    del c["exp"]
    expect_raises(AuthenticationError, "tokens must carry an expiry", service.authenticate, make_token(c))


@pytest.mark.parametrize("exp", ["9999999999", None, True, 1.5e12])
def test_non_integer_expiry_rejected(service, exp):
    expect_raises(AuthenticationError, f"exp={exp!r} is not a valid expiry", service.authenticate, token(exp=exp))


def test_token_valid_until_one_second_before_expiry(service):
    assert service.authenticate(token(exp=NOW + 1)).user_id == "alice"


def test_expiry_uses_injected_clock():
    clock = Clock()
    svc = DocumentService(SECRET, clock)
    tok = token(exp=NOW + 10)
    assert svc.authenticate(tok)
    clock.now = NOW + 10
    expect_raises(AuthenticationError, "clock reached exp", svc.authenticate, tok)
