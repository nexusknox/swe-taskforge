import pytest
from docvault_testkit import SECRET, Clock, expect_raises, token

from docvault import AuthenticationError, DocumentService, NotFound, PermissionDenied


@pytest.fixture
def service():
    return DocumentService(SECRET, Clock())


# --- AC4 -------------------------------------------------------------------------


def test_admin_can_create_and_update_tenant_documents(service):
    admin = token("carol", role="admin")
    doc = service.create(admin, title="Policy", body="v1", visibility="tenant")
    other = service.create(token("alice"), title="Memo", body="m1", visibility="tenant")
    assert service.update(admin, other.id, body="m2").body == "m2"
    assert doc.owner_id == "carol"


@pytest.mark.parametrize("role", ["superuser", "root", "ADMIN", ""])
def test_unknown_roles_rejected_at_authentication(service, role):
    expect_raises(AuthenticationError, f"role {role!r} is not a valid role", service.authenticate, token(role=role))


def test_editor_with_share_can_update(service):
    alice = token("alice")
    doc = service.create(alice, title="Draft", body="v1")
    service.share(alice, doc.id, user_id="dave")
    assert service.update(token("dave", role="editor"), doc.id, body="v2").body == "v2"


def test_shared_viewer_cannot_update(service):
    alice = token("alice")
    doc = service.create(alice, title="Draft", body="v1")
    service.share(alice, doc.id, user_id="erin")
    expect_raises(PermissionDenied, "shared viewer must not update", service.update, token("erin", role="viewer"), doc.id, body="x")


# --- AC5 -------------------------------------------------------------------------


def test_admin_listing_excludes_other_tenants(service):
    service.create(token("alice", tenant="acme"), title="A", body="a", visibility="tenant")
    mine = service.create(token("gus", tenant="globex"), title="G", body="g", visibility="tenant")
    listed = [d.id for d in service.list_visible(token("zed", tenant="globex", role="admin"))]
    assert listed == [mine.id], "an admin must only see their own tenant's documents"


def test_cross_tenant_delete_is_not_found_and_harmless(service):
    doc = service.create(token("alice", tenant="acme"), title="A", body="a")
    expect_raises(NotFound, "cross-tenant delete", service.delete, token("zed", tenant="globex", role="admin"), doc.id)
    assert service.exists(doc.id)


def test_same_user_id_in_another_tenant_is_not_the_owner(service):
    doc = service.create(token("alice", tenant="acme"), title="A", body="a")
    expect_raises(NotFound, "user ids are only unique per tenant", service.get, token("alice", tenant="globex"), doc.id)


# --- AC6 -------------------------------------------------------------------------


def test_shared_viewer_can_read_but_not_delete(service):
    alice = token("alice")
    doc = service.create(alice, title="Spec", body="s")
    service.share(alice, doc.id, user_id="erin")
    erin = token("erin", role="viewer")
    assert service.get(erin, doc.id).body == "s"
    expect_raises(PermissionDenied, "shared viewer must not delete", service.delete, erin, doc.id)


def test_only_owner_or_admin_can_share(service):
    doc = service.create(token("alice"), title="T", body="t", visibility="tenant")
    expect_raises(PermissionDenied, "non-owner editor sharing", service.share, token("bob", role="editor"), doc.id, user_id="x")


def test_tenant_admin_can_delete_member_document(service):
    doc = service.create(token("alice"), title="T", body="t")
    service.delete(token("carol", role="admin"), doc.id)
    assert not service.exists(doc.id)
