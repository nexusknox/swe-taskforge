from __future__ import annotations

from .transport import Response


class PaymentsError(Exception):
    """Base class for client errors."""


class ApiError(PaymentsError):
    """The API answered with a non-retryable error status."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message

    @classmethod
    def from_response(cls, response: Response) -> ApiError:
        error = (response.body or {}).get("error") or {}
        return cls(response.status, str(error.get("code", "unknown")), str(error.get("message", "")))


class RetriesExhausted(PaymentsError):
    """Every attempt failed with a transient error."""

    def __init__(self, attempts: int, last_error: Exception | None):
        super().__init__(f"gave up after {attempts} attempts: {last_error}")
        self.attempts = attempts
        self.last_error = last_error
