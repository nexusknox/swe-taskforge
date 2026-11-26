"""Document service: authenticates every call, then applies the policy."""

from __future__ import annotations

import itertools
from collections.abc import Callable

from .errors import NotFound, PermissionDenied
from .policy import Action, Document, Principal, Role, can, has_role_at_least
from .tokens import verify_token


class DocumentService:
    def __init__(self, secret: bytes, clock: Callable[[], int]):
        self._secret = secret
        self._clock = clock
        self._docs: dict[str, Document] = {}
        self._ids = itertools.count(1)

    # -- authentication -----------------------------------------------------
    def authenticate(self, token: str) -> Principal:
        claims = verify_token(self._secret, token, now=self._clock())
        return Principal(user_id=claims["sub"], tenant_id=claims["tenant"], role=claims["role"])

    # -- helpers --------------------------------------------------------------
    def _load(self, principal: Principal, doc_id: str) -> Document:
        doc = self._docs.get(doc_id)
        # Documents the caller cannot read are indistinguishable from missing ones.
        if doc is None or not can(principal, Action.READ, doc):
            raise NotFound(doc_id)
        return doc

    def _require(self, principal: Principal, action: Action, doc: Document) -> None:
        if not can(principal, action, doc):
            raise PermissionDenied(f"{principal.user_id} may not {action.value} {doc.id}")

    # -- operations -----------------------------------------------------------
    def create(self, token: str, *, title: str, body: str, visibility: str = "private") -> Document:
        principal = self.authenticate(token)
        if not has_role_at_least(principal, Role.EDITOR):
            raise PermissionDenied("viewers cannot create documents")
        if visibility not in ("private", "tenant"):
            raise ValueError(f"unknown visibility {visibility!r}")
        doc = Document(
            id=f"doc-{next(self._ids)}",
            tenant_id=principal.tenant_id,
            owner_id=principal.user_id,
            title=title,
            body=body,
            visibility=visibility,
        )
        self._docs[doc.id] = doc
        return doc

    def get(self, token: str, doc_id: str) -> Document:
        return self._load(self.authenticate(token), doc_id)

    def update(self, token: str, doc_id: str, *, body: str) -> Document:
        principal = self.authenticate(token)
        doc = self._load(principal, doc_id)
        self._require(principal, Action.UPDATE, doc)
        doc.body = body
        return doc

    def delete(self, token: str, doc_id: str) -> None:
        principal = self.authenticate(token)
        doc = self._load(principal, doc_id)
        self._require(principal, Action.DELETE, doc)
        del self._docs[doc_id]

    def share(self, token: str, doc_id: str, *, user_id: str) -> Document:
        principal = self.authenticate(token)
        doc = self._load(principal, doc_id)
        self._require(principal, Action.SHARE, doc)
        doc.shared_with.add(user_id)
        return doc

    def list_visible(self, token: str) -> list[Document]:
        principal = self.authenticate(token)
        return sorted(
            (d for d in self._docs.values() if can(principal, Action.READ, d)),
            key=lambda d: d.id,
        )

    # -- test/ops helper (bypasses auth; never exposed over the network) ------
    def exists(self, doc_id: str) -> bool:
        return doc_id in self._docs
