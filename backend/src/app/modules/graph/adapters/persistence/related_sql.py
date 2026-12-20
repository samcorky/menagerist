"""What a related step gives, as SQL correlated to the item (`NodeModel`).

The twin of `related_eval`. A count is the live connections of the relationship (and
its subtypes) the item has in the direction asked, to live items the viewer can see;
a connection counts once, whichever end the item is at.
"""

from typing import TYPE_CHECKING, Any

from sqlalchemy import Numeric, and_, case, cast, func, literal, or_, select, true

from app.modules.graph.adapters.persistence.models import EdgeModel, NodeModel
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from sqlalchemy.sql.elements import ColumnElement

    from app.modules.graph.domain.expression import Related
    from app.modules.graph.domain.query import RelationshipInfo
    from app.shared_kernel.content_filter import ContentFilter

type _Expr = ColumnElement[Any]


def related_sql(
    relationships: Mapping[str, RelationshipInfo], scope: ContentFilter | None
) -> Callable[[Related], _Expr]:
    """The SQL of each related step for items the viewer in `scope` can see.

    With no `scope` there is no viewer to count for, so a step is missing (NULL).
    """

    def step(related: Related) -> _Expr:
        if scope is None:
            return cast(literal(None), Numeric)
        info = relationships.get(related.relationship)
        sides = (
            []
            if info is None
            else [
                (side, types)
                for side in ("out", "in")
                if (types := info.ends_at(side, related.direction))
            ]
        )
        if not sides:
            return literal(0, Numeric)
        far = NodeModel.__table__.alias()
        far_id = case(
            (EdgeModel.source_id == NodeModel.id, EdgeModel.target_id),
            else_=EdgeModel.source_id,
        )
        ends = or_(
            *(
                and_(
                    (EdgeModel.source_id if side == "out" else EdgeModel.target_id)
                    == NodeModel.id,
                    EdgeModel.type.in_(types),
                )
                for side, types in sides
            )
        )
        total = (
            select(func.count())
            .select_from(EdgeModel.__table__.join(far, far.c.id == far_id))
            .where(
                ends,
                EdgeModel.deleted_at.is_(None),
                owned_by(EdgeModel, scope.user_id),
                far.c.deleted_at.is_(None),
                true() if scope.user_id is None else far.c.owner_id == scope.user_id,
            )
            .scalar_subquery()
        )
        return cast(total, Numeric)

    return step


__all__ = ["related_sql"]
