from typing import TYPE_CHECKING, Any

from app.modules.collections.domain.definition_warning import DefinitionWarning
from app.modules.collections.domain.errors import InvalidDefinitionError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.shared_kernel.content_filter import ContentFilter


class InMemoryConnectionLookup:
    """`ConnectionLookup` over a settable number of connections, for tests.

    A definition is not evaluated: `count` connections match, whatever it says.
    A definition listed in `stale` raises a warning, and one in `broken` is refused.
    """

    def __init__(self, count: int = 0) -> None:
        self.count = count
        self.stale: dict[str, str] = {}
        self.broken: set[str] = set()

    async def check(
        self, definition: Mapping[str, Any], scope: ContentFilter
    ) -> list[DefinitionWarning]:
        """Refuse a `broken` definition; warn about a `stale` one."""
        marker = str(definition.get("marker", ""))
        if marker in self.broken:
            raise InvalidDefinitionError(
                "Not something a connection has.", path="where"
            )
        if marker in self.stale:
            return [DefinitionWarning(path="where", message=self.stale[marker])]
        return []

    async def count_matching(
        self, definition: Mapping[str, Any], scope: ContentFilter, *, cap: int | None
    ) -> tuple[int, bool]:
        """Count `count` connections, up to `cap` (`None` for all)."""
        if cap is None:
            return self.count, False
        return min(self.count, cap), self.count > cap
