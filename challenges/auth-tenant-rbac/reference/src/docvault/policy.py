"""Authorization policy: who may do what to which document."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Role(str, Enum):
    VIEWER = "viewer"
    EDITOR = "editor"
    ADMIN = "admin"


# Explicit ranks: role names must never be compared as strings
# ("viewer" > "editor" > "admin" alphabetically, the opposite of privilege).
ROLE_RANK = {Role.VIEWER: 1, Role.EDITOR: 2, Role.ADMIN: 3}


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


def _rank(role: str) -> int:
    try:
        return ROLE_RANK[Role(role)]
    except ValueError:
        return 0  # unknown roles have no privileges


def has_role_at_least(principal: Principal, minimum: Role) -> bool:
    return _rank(principal.role) >= ROLE_RANK[minimum]


def can(principal: Principal, action: Action, doc: Document) -> bool:
    # Tenant isolation applies to everyone, administrators included:
    # an admin is an admin *of their own tenant*.
    if principal.tenant_id != doc.tenant_id:
        return False

    is_owner = principal.user_id == doc.owner_id
    is_admin = has_role_at_least(principal, Role.ADMIN)
    can_read = is_owner or is_admin or doc.visibility == "tenant" or principal.user_id in doc.shared_with

    if action is Action.READ:
        return can_read
    if action is Action.UPDATE:
        return is_owner or (can_read and has_role_at_least(principal, Role.EDITOR))
    if action in (Action.DELETE, Action.SHARE):
        return is_owner or is_admin
    return False
