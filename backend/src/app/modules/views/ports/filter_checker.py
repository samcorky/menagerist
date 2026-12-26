from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.views.domain.view_warning import ViewWarning
    from app.shared_kernel.content_filter import ContentFilter


class FilterChecker(Protocol):
    """Judges a view's filter, a search query that another module understands."""

    async def check(
        self, query: Mapping[str, Any], scope: ContentFilter
    ) -> list[ViewWarning]:
        """Return warnings for parts of `query` that no longer apply.

        Raises:
            InvalidViewError: If the query is malformed.
        """
        ...
