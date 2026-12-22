from app.modules.enrichment.domain.source_health import SourceFailure
from app.shared_kernel.errors import (
    ConflictError,
    NotFoundError,
    TooManyRequestsError,
    UnavailableError,
    ValidationError,
)


class ProviderUnavailableError(UnavailableError):
    """Raised when a source could not be reached or sent a reply that cannot be read.

    `failure` says why, for the source's health on the Status page; the message is
    what the person sees. `retry_after` is the seconds the source asked for before
    it is sent anything again.
    """

    def __init__(
        self,
        message: str = "",
        *,
        failure: SourceFailure = SourceFailure.UNREACHABLE,
        retry_after: int | None = None,
    ) -> None:
        """Initialise with the message shown and the kind of failure."""
        super().__init__(*([message] if message else []))
        self.failure = failure
        self.retry_after = retry_after


class ProviderBusyError(TooManyRequestsError):
    """Raised when this server is already looking things up as fast as it may."""


class UnknownProviderError(NotFoundError):
    """Raised when a provider key is not one this server has."""


class ProviderDisabledError(ConflictError):
    """Raised when a provider exists but an administrator has not turned it on."""


class PicturesNotSavableError(ConflictError):
    """Raised when a source's terms do not let its pictures be kept."""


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


class NothingToTakeBackError(ConflictError):
    """Raised when a field no longer holds what a source gave it."""


class LinkNotFoundError(NotFoundError):
    """Raised when an item is not matched to a source."""


class UndoUnavailableError(NotFoundError):
    """Raised when an undo has run out, was used, or is not for this item or person."""


class RunNotFoundError(NotFoundError):
    """Raised when a run does not exist or belongs to someone else."""


class FindingNotFoundError(NotFoundError):
    """Raised when a finding does not exist or belongs to someone else."""


class InvalidRunStateError(ConflictError):
    """Raised when a run is not in a state that allows what was asked."""
