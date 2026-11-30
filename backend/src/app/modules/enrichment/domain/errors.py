from app.shared_kernel.errors import (
    ConflictError,
    NotFoundError,
    UnavailableError,
    ValidationError,
)


class ProviderUnavailableError(UnavailableError):
    """Raised when a source could not be reached or sent a reply that cannot be read."""


class UnknownProviderError(NotFoundError):
    """Raised when a provider key is not one this server has."""


class ProviderDisabledError(ConflictError):
    """Raised when a provider exists but an administrator has not turned it on."""


class UnknownRecordKindError(ValidationError):
    """Raised when a provider does not search the kind of record asked for."""
