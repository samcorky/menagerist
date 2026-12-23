from typing import Any

from app.shared_kernel.errors import ConflictError, NotFoundError, ValidationError


class InvalidSchemaError(ValidationError):
    """Raised when attributes_schema is not valid JSON Schema."""


class InvalidAttributesError(ValidationError):
    """Raised when node or edge attributes fail schema validation."""

    def __init__(self, errors: list[dict[str, Any]]) -> None:
        self.validation_errors = errors
        super().__init__(errors[0]["message"] if errors else "Invalid attributes")


class NodeNotFoundError(NotFoundError):
    """Raised when a requested node does not exist."""


class HistoryEntryNotFoundError(NotFoundError):
    """Raised when a requested history entry does not exist."""


class NotUndoableError(ValidationError):
    """Raised when an entry is not a change that can be put back."""


class CollectionNotFoundError(NotFoundError):
    """Raised when a requested collection does not exist."""


class EdgeNotFoundError(NotFoundError):
    """Raised when a requested edge does not exist."""


class NodeTypeNotFoundError(NotFoundError):
    """Raised when a requested node type does not exist."""


class NodeTypeSlugConflictError(ConflictError):
    """Raised when a node type with the given slug already exists."""


class EdgeTypeNotFoundError(NotFoundError):
    """Raised when a requested edge type does not exist."""


class EdgeTypeSlugConflictError(ConflictError):
    """Raised when an edge type with the given slug already exists."""


class NodeTypeInUseError(ConflictError):
    """Raised when removing an item type that items still use."""


class NodeTypeDeletedError(ConflictError):
    """Raised when undeleting an item whose item type has since been deleted."""


class EdgeTypeDeletedError(ConflictError):
    """Raised when restoring a connection whose type has since been deleted."""


class ConnectionEndMissingError(ConflictError):
    """Raised when restoring a connection to an item that is deleted or gone."""


class EdgeTypeInUseError(ConflictError):
    """Raised when deleting an edge type still referenced by existing edges."""


class InvalidParentTypeError(ValidationError):
    """Raised when a type cannot be a subtype of the named parent."""


class EdgeTypeHasSubtypesError(ConflictError):
    """Raised when deleting a connection type that still has subtypes."""


class NodeTypeHasSubtypesError(ConflictError):
    """Raised when deleting an item type that still has subtypes."""


class ItemTypeNotAllowedError(ValidationError):
    """Raised when an item's type is outside a connection type's limit."""


class RelationshipHoldsNothingError(ValidationError):
    """Raised when a contents or path is asked of a relationship that holds nothing."""
