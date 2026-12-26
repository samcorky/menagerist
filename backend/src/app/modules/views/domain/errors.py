from app.shared_kernel.errors import NotFoundError, ValidationError


class InvalidViewError(ValidationError):
    """Raised when a saved view's name, slug or setup is not acceptable."""


class ViewNotFoundError(NotFoundError):
    """Raised when a requested saved view does not exist."""
