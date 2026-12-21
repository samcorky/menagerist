"""Scheduling errors translated by the shared exception handlers."""

from app.shared_kernel.errors import ConflictError, NotFoundError


class InvalidRunTransitionError(ConflictError):
    """A run cannot enter the requested state."""


class LostClaimError(ConflictError):
    """The caller no longer owns a running job."""


class UnknownRunError(NotFoundError):
    """No run exists with the requested identifier."""


class UnknownJobError(NotFoundError):
    """No job is registered with the requested key."""


class DuplicateJobError(ConflictError):
    """A job key was registered more than once."""


class RunNowNotAllowedError(ConflictError):
    """The registered job cannot be requested manually."""


class RunNowRequirementError(ConflictError):
    """A manual run of this job is allowed only with certain input values."""


class OnDemandNotAllowedError(ConflictError):
    """The registered job cannot be queued for work someone started."""
