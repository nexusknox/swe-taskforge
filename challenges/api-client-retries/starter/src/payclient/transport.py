"""Minimal HTTP transport abstraction (stands in for an HTTP library).

The client never talks to the network directly: it sends ``Request`` objects
through a ``Transport``. Production code plugs in an HTTP implementation;
tests plug in an in-memory fake.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class TransportError(Exception):
    """The request may or may not have reached the server (no response received)."""


class TransportTimeout(TransportError):
    pass


class ConnectionFailed(TransportError):
    pass


@dataclass(frozen=True)
class Request:
    method: str
    path: str
    headers: dict[str, str] = field(default_factory=dict)
    query: dict[str, Any] = field(default_factory=dict)
    json: dict[str, Any] | None = None

    def header(self, name: str) -> str | None:
        return _lookup(self.headers, name)


@dataclass(frozen=True)
class Response:
    status: int
    body: dict[str, Any] | None = None
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    def header(self, name: str) -> str | None:
        """Case-insensitive header lookup."""
        return _lookup(self.headers, name)


def _lookup(headers: dict[str, str], name: str) -> str | None:
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return value
    return None


class Transport(Protocol):
    def send(self, request: Request) -> Response: ...
