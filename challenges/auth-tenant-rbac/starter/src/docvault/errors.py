class DocVaultError(Exception):
    """Base class for all DocVault errors."""


class AuthenticationError(DocVaultError):
    """The request's credentials are missing, malformed, forged or expired (HTTP 401)."""


class PermissionDenied(DocVaultError):
    """The caller can see the resource but may not perform this action (HTTP 403)."""


class NotFound(DocVaultError):
    """The resource does not exist *or the caller is not allowed to know it exists* (HTTP 404)."""
