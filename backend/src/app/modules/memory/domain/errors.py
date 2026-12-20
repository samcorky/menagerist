"""Memory errors translated by the shared exception handlers."""

from app.shared_kernel.errors import NotFoundError, ValidationError


class UnknownMemoryListError(NotFoundError):
    """No remembered list exists with the requested key."""

    def __init__(self, key: str) -> None:
        super().__init__(f"Unknown list: {key}")
        self.key = key


class InvalidMemoryEntryError(ValidationError):
    """An entry does not fit its list: a missing or stray field, or too long."""

    def __init__(self, list_key: str, reason: str) -> None:
        super().__init__(f"Invalid entry for {list_key}: {reason}")
        self.list_key = list_key
