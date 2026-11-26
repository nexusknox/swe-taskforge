import pytest
from docvault_testkit import SECRET, Clock, expect_raises, token

from docvault import DocumentService, NotFound, PermissionDenied


@pytest.fixture
def service():
    return DocumentService(SECRET, Clock())


# --- AC4: roles are enforced by privilege level ---------------------------------


def test_viewer_cannot_update_tenant_document(service):
    doc = service.create(token("alice", role="editor"), title="Plan", body="v1", visibility="tenant")
    expect_raises(
        PermissionDenied,
        "a viewer must not update a tenant-visible document",
        service.update,
        token("bob", role="viewer"),
        doc.id,
        body="defaced",
    )
    assert service.get(token("alice"), doc.id).body == "v1"


def test_viewer_cannot_create(service):
    expect_raises(
        PermissionDenied, "a viewer must not create documents", service.create, token("bob", role="viewer"),
        title="x", body="y",
    )


# --- AC5: tenants are isolated ------------------------------------------------------


def test_admin_of_another_tenant_cannot_read(service):
    doc = service.create(token("alice", tenant="acme"), title="Payroll", body="secret", visibility="tenant")
    expect_raises(
        NotFound,
        "an admin of another tenant must get NotFound",
        service.get,
        token("zed", tenant="globex", role="admin"),
        doc.id,
    )


def test_member_of_another_tenant_cannot_read(service):
    doc = service.create(token("alice", tenant="acme"), title="Roadmap", body="b", visibility="tenant")
    expect_raises(NotFound, "cross-tenant read", service.get, token("yan", tenant="globex", role="editor"), doc.id)


# --- AC6: ownership and sharing ---------------------------------------------------


def test_owner_has_full_control(service):
    alice = token("alice")
    doc = service.create(alice, title="Notes", body="v1")
    assert service.get(alice, doc.id).body == "v1"
    assert service.update(alice, doc.id, body="v2").body == "v2"
    assert "bob" in service.share(alice, doc.id, user_id="bob").shared_with
    service.delete(alice, doc.id)
    assert not service.exists(doc.id)


def test_private_document_hidden_from_tenant_members(service):
    doc = service.create(token("alice"), title="Diary", body="private")
    expect_raises(NotFound, "private document must look missing", service.get, token("bob", role="editor"), doc.id)
    assert doc.id not in [d.id for d in service.list_visible(token("bob", role="editor"))]
