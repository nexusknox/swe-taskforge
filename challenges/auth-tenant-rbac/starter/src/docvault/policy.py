"""Authorization policy: who may do what to which document."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Role(str, Enum):
    VIEWER = "viewer"
    EDITOR = "editor"
    ADMIN = "admin"


class Action(str, Enum):
    READ = "read"
    UPDATE = "update"
    DELETE = "delete"
    SHARE = "share"


@dataclass(frozen=True)
class Principal:
    user_id: str
    tenant_id: str
    role: str


@dataclass
class Document:
    id: str
    tenant_id: str
    owner_id: str
    title: str
    body: str
    visibility: str = "private"  # "private" | "tenant"
    shared_with: set[str] = field(default_factory=set)


def has_role_at_least(principal: Principal, minimum: Role) -> bool:
    return principal.role >= minimum.value


def can(principal: Principal, action: Action, doc: Document) -> bool:
    if principal.role != Role.ADMIN.value and principal.tenant_id != doc.tenant_id:
        return False

    is_owner = principal.user_id == doc.owner_id
    is_admin = principal.role == Role.ADMIN.value
    can_read = is_owner or is_admin or doc.visibility == "tenant" or principal.user_id in doc.shared_with

    if action is Action.READ:
        return can_read
    if action is Action.UPDATE:
        return is_owner or (can_read and has_role_at_least(principal, Role.EDITOR))
    if action in (Action.DELETE, Action.SHARE):
        return is_owner or is_admin
    return False
