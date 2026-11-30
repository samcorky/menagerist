from app.shared_kernel.errors import ConflictError, NotFoundError, ValidationError


class UnknownProviderError(NotFoundError):
    """Raised when a provider key is not one this server has."""


class ProviderDisabledError(ConflictError):
    """Raised when a provider exists but an administrator has not turned it on."""


class UnknownRecordKindError(ValidationError):
    """Raised when a provider does not search the kind of record asked for."""
