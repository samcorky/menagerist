from typing import TYPE_CHECKING, Any

from app.modules.views.domain.errors import InvalidViewError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.views.domain.view_warning import ViewWarning
    from app.shared_kernel.content_filter import ContentFilter


class InMemoryFilterChecker:
    """`FilterChecker` for tests.

    It only requires `where` to be absent or an object, and returns whatever is set in
    `warnings`. It does not understand conditions.
    """

    def __init__(self, warnings: list[ViewWarning] | None = None) -> None:
        self.warnings: list[ViewWarning] = list(warnings or ())

    async def check(
        self, query: Mapping[str, Any], scope: ContentFilter
    ) -> list[ViewWarning]:
        """Return the configured warnings, or raise if `where` is not an object."""
        where = query.get("where")
        if where is not None and not isinstance(where, dict):
            raise InvalidViewError("where: Expected an object.")
        return list(self.warnings)
