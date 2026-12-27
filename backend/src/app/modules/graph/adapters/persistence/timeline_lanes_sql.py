"""Which lanes each date of a timeline is in, in SQL; see `TimelineOf.lanes`.

The dates arrive numbered (`rid`) with what holds each: `on`, `holder`, `type` and, for
a connection, the items at its `source` and `target`.
"""

from typing import TYPE_CHECKING, Any, Literal

from sqlalchemy import (
    Select,
    String,
    Text,
    and_,
    cast,
    false,
    func,
    not_,
    null,
    or_,
    select,
    true,
    union,
    union_all,
)
from sqlalchemy.orm import aliased

from app.modules.graph.adapters.persistence.aggregate_sql import group_rows
from app.modules.graph.adapters.persistence.models import NodeModel
from app.modules.graph.domain.timeline import DateOn
from app.platform.orm_mixins import owned_by

if TYPE_CHECKING:
    from sqlalchemy import ColumnElement, CompoundSelect, FromClause

    from app.modules.graph.domain.aggregate import ResolvedGroup
    from app.modules.graph.domain.timeline import LaneFilter
    from app.shared_kernel.content_filter import ContentFilter


def _live(model: Any, scope: ContentFilter) -> ColumnElement[bool]:  # noqa: ANN401
    return and_(model.deleted_at.is_(None), owned_by(model, scope.user_id))


def lane_members(
    rows: FromClause, group: ResolvedGroup, scope: ContentFilter, rid: str = "rid"
) -> CompoundSelect[Any]:
    """`rid`, `gkey` and `glabel` for each lane with a key that a date is in.

    `rid` names the column that numbers the dates.

    A date in none has no row. One may have a lane twice, once from each end.
    """
    on_connection = rows.c.on == DateOn.CONNECTION.value
    number = rows.c[rid].label("rid")
    reads: list[Select[*tuple[Any, ...]]] = []
    following: ColumnElement[bool] = false()
    if group.group.by == "related":
        info = group.related
        assert info is not None
        # A connection of the kind the lanes follow is under the item at its far end.
        sides: tuple[tuple[Any, Literal["out", "in"]], ...] = (
            (rows.c.target, "out"),
            (rows.c.source, "in"),
        )
        for end, side in sides:
            slugs = info.ends_at(side, group.group.direction)
            counted = and_(on_connection, rows.c.type.in_(slugs))
            following = or_(following, counted)
            far = aliased(NodeModel)
            reads.append(
                select(
                    number,
                    cast(far.id, String).label("gkey"),
                    far.name.label("glabel"),
                )
                .join(far, far.id == end)
                .where(counted, _live(far, scope))
            )
    ends = union_all(
        select(number, rows.c.holder.label("item")).where(not_(on_connection)),
        *(
            select(number, end.label("item")).where(on_connection, not_(following))
            for end in (rows.c.source, rows.c.target)
        ),
    ).subquery("lane_ends")
    grouped = group_rows(group, scope)
    label = grouped.c.glabel if group.group.by == "related" else cast(null(), Text)
    reads.append(
        select(ends.c.rid, grouped.c.gkey, label.label("glabel"))
        .select_from(ends)
        .join(NodeModel, NodeModel.id == ends.c.item)
        .join(grouped, true())
        .where(_live(NodeModel, scope), grouped.c.gkey.is_not(None))
    )
    return union_all(*reads)


def lanes_by_row(
    rows: FromClause, group: ResolvedGroup, scope: ContentFilter, rid: str = "rid"
) -> Select[*tuple[Any, ...]]:
    """`rid` and the `lanes` of a date, as `[key, label]` pairs.

    A date in no lane with a key has no row.
    """
    members = lane_members(rows, group, scope, rid).subquery("lane_members")
    pair = func.jsonb_build_array(members.c.gkey, members.c.glabel)
    return select(
        members.c.rid,
        func.jsonb_agg(pair.distinct()).label("lanes"),
    ).group_by(members.c.rid)


def kept(
    rows: FromClause,
    group: ResolvedGroup,
    scope: ContentFilter,
    keep: LaneFilter,
    members: FromClause | None = None,
) -> Select[Any] | CompoundSelect[Any]:
    """The `rid` of each date of `rows` that `keep` keeps, once, to join to.

    Read from the lanes' members, not from each date's lanes gathered up, and joined
    rather than looked up: a lookup of many is done once per date. `members` are those
    `lane_members` gives, when they are read for more than one filter.
    """
    if members is None:
        members = lane_members(rows, group, scope).subquery("kept_members")
    named = sorted(key for key in keep.keys if key is not None)
    wanted: list[Select[Any] | CompoundSelect[Any]] = []
    if named:
        wanted.append(select(members.c.rid).where(members.c.gkey.in_(named)))
    if keep.beyond is not None:
        wanted.append(
            select(members.c.rid).where(members.c.gkey.not_in(sorted(keep.beyond)))
        )
    if None in keep.keys:
        wanted.append(select(rows.c.rid).except_(select(members.c.rid)))
    if not wanted:
        return select(rows.c.rid).where(false())
    if len(wanted) > 1:
        return union(*wanted)
    (only,) = wanted
    # What is left out of the members is each once already.
    return only.distinct() if isinstance(only, Select) else only
