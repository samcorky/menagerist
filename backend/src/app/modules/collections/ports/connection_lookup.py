from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.collections.domain.definition_warning import DefinitionWarning
    from app.shared_kernel.content_filter import ContentFilter


class ConnectionLookup(Protocol):
    """Judges and counts a collection of connections, which another module understands.

    The sibling of `ItemLookup` and `DefinitionChecker` for the connection query
    language, which has its own fields and conditions.
    """

    async def check(
        self, definition: Mapping[str, Any], scope: ContentFilter
    ) -> list[DefinitionWarning]:
        """Return warnings for parts of `definition` that no longer apply.

        Raises:
            InvalidDefinitionError: With the path of the first bad condition, if
                the definition is malformed.
        """
        ...

    async def count_matching(
        self, definition: Mapping[str, Any], scope: ContentFilter, *, cap: int | None
    ) -> tuple[int, bool]:
        """Return how many connections in `scope` match `definition`, and if capped.

        The count stops at `cap`; `None` counts every match. A stale definition
        matches nothing, and one that cannot be read counts as `(0, False)`;
        neither raises.
        """
        ...
