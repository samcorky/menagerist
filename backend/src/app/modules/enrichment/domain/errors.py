from app.shared_kernel.errors import (
    ConflictError,
    NotFoundError,
    TooManyRequestsError,
    UnavailableError,
    ValidationError,
)


class ProviderUnavailableError(UnavailableError):
    """Raised when a source could not be reached or sent a reply that cannot be read."""


class ProviderBusyError(TooManyRequestsError):
    """Raised when this server is already looking things up as fast as it may."""


class UnknownProviderError(NotFoundError):
    """Raised when a provider key is not one this server has."""


class ProviderDisabledError(ConflictError):
    """Raised when a provider exists but an administrator has not turned it on."""


class UnknownRecordKindError(ValidationError):
    """Raised when a provider does not search the kind of record asked for."""


class TypeNotFoundError(NotFoundError):
    """Raised when an item type does not exist or belongs to someone else."""


class ItemNotFoundError(NotFoundError):
    """Raised when an item does not exist or belongs to someone else."""


class SourceNotUsedError(ValidationError):
    """Raised when an item type is not set up to be enriched from a source."""


class StorageNotAllowedError(ConflictError):
    """Raised when a source's terms do not let its values be kept on an item."""


class UndoUnavailableError(NotFoundError):
    """Raised when an undo has run out, was used, or is not for this item or person."""
