"""The condition tree behind advanced search: structure, limits and parsing.

A query is plain JSON on the wire and in storage. `parse_query` turns it into
frozen dataclasses, rejecting anything malformed with the path of the problem.
Checking fields against item types happens in the application layer.
"""

import re
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Final, Literal, cast

from app.modules.graph.domain.edge import Edge
from app.modules.graph.domain.expression import ComputedFields, Related, where_json
from app.modules.graph.domain.location import MAX_RADIUS_M, AreaRef, Box, NearPoint
from app.modules.graph.domain.node import Node
from app.modules.graph.domain.reach import InvalidReachDepthError, check_depth
from app.shared_kernel.content_filter import ContentFilter
from app.shared_kernel.errors import ValidationError
from app.shared_kernel.outline import Outline

QUERY_VERSION: Final = 1
MAX_DEPTH: Final = 4
MAX_CONDITIONS: Final = 50
MAX_TEXT_LENGTH: Final = 200
MAX_LIST_LENGTH: Final = 50
_MAX_COUNT: Final = 1000
MAX_SORT_KEYS: Final = 3

_OPERATORS: Final = frozenset(
    {
        "=",
        "!=",
        "~",
        ">",
        ">=",
        "<",
        "<=",
        "between",
        "in",
        "not_in",
        "empty",
        "not_empty",
        "has",
        "incomplete",
        "complete",
        "near",
        "within",
        "in_area",
    }
)
_NO_VALUE: Final = frozenset({"empty", "not_empty", "incomplete", "complete"})
# Each matches items of the named type for which its positive form does not.
COMPLEMENT_OPERATORS: Final[Mapping[str, str]] = {"!=": "=", "not_in": "in"}
_DATE_OPERATORS: Final = frozenset({"=", ">", ">=", "<", "<=", "between"})
_PLACE_OPERANDS: Final[Mapping[str, type]] = {
    "near": NearPoint,
    "within": Box,
    "in_area": AreaRef,
}
_GROUP_OPS: Final = ("and", "or", "not")
_SORT_BYS: Final = frozenset(
    {
        "name",
        "created",
        "updated",
        "edited",
        "field",
        "connection_field",
        "linked_field",
        "distance",
        "relevance",
    }
)
_MEDIA_TYPES: Final = frozenset({"image", "document"})
# A set of an item's media is named by a media field's key, as the media module checks.
_SET_KEY: Final = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_BETWEEN_LENGTH: Final = 2
_REL: Final = re.compile(r"([+-]?[0-9]{1,3})([dwmy])")
_INF: Final = float("inf")


class InvalidQueryError(ValidationError):
    """Raised when a query is malformed or does not fit the item types."""

    def __init__(self, message: str, *, path: str = "") -> None:
        super().__init__(f"{path}: {message}" if path else message)
        self.path = path


def _add_months(day: date, months: int) -> date:
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    last = (date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day.day, last))


@dataclass(frozen=True, kw_only=True)
class RelativeDate:
    """A date as an offset from today, evaluated at read time."""

    amount: int
    unit: Literal["d", "w", "m", "y"]

    def resolve(self, today: date) -> date:
        """Return the date `amount` units from `today`, clamping month ends."""
        if self.unit == "d":
            return today + timedelta(days=self.amount)
        if self.unit == "w":
            return today + timedelta(weeks=self.amount)
        months = self.amount * (12 if self.unit == "y" else 1)
        return _add_months(today, months)


@dataclass(frozen=True, kw_only=True)
class FieldReference:
    """Another top-level field on the same item, as the value to compare with."""

    key: str


@dataclass(frozen=True, kw_only=True)
class Money:
    """An amount in one currency."""

    value: float
    currency: str


type Scalar = str | int | float | bool
type Operand = (
    Scalar
    | Money
    | NearPoint
    | Box
    | AreaRef
    | RelativeDate
    | FieldReference
    | tuple[Operand, ...]
)


@dataclass(frozen=True, kw_only=True)
class TextCondition:
    """Free text across name, description and searchable values.

    With `connections`, the text held on the item's own live connections counts too.
    """

    q: str
    connections: bool = False


@dataclass(frozen=True, kw_only=True)
class DescriptionCondition:
    """Words in the description (`~`), or whether it is blank (`empty`)."""

    op: Literal["~", "empty", "not_empty"]
    value: str | None = None


@dataclass(frozen=True, kw_only=True)
class NameCondition:
    """Words in the name (`~`), or the whole name (`=`)."""

    op: Literal["~", "="]
    value: str


@dataclass(frozen=True, kw_only=True)
class TypeCondition:
    """The item's type is one of (`any`) or none of (`none`) these types.

    With no `slugs` it is every type: `any` is "has an item type" and `none` is "has
    no item type". With some, `none` also matches an item with no type.
    """

    slugs: tuple[str, ...] = ()
    mode: Literal["any", "none"] = "any"


@dataclass(frozen=True, kw_only=True)
class FavouriteCondition:
    """The item is, or is not, a favourite."""

    value: bool


@dataclass(frozen=True, kw_only=True)
class TagCondition:
    """The item carries any, all or none of these tags."""

    mode: Literal["any", "all", "none"]
    tags: tuple[str, ...]


@dataclass(frozen=True, kw_only=True)
class MediaCondition:
    """The item has (`has`) or lacks (`none`) ready media of the caller's own.

    `type` narrows to images or to everything else (documents). `field` narrows to one
    set of the item's media: the key of one of its type's media fields. The default set
    has no key, so it cannot be asked for alone. `cover` narrows to the file that is the
    item's cover (true) or to the files that are not (false); with neither, any file
    counts.
    """

    mode: Literal["has", "none"]
    type: Literal["image", "document"] | None = None
    field: str | None = None
    cover: bool | None = None


@dataclass(frozen=True, kw_only=True)
class SourcePictureCondition:
    """A source has (`has`) or has not (`none`) offered a picture for the item.

    It is the picture shown live on a card when the item has no cover of its own,
    which only a match to a source's record can give. It says nothing of the person's
    own files.
    """

    mode: Literal["has", "none"]


@dataclass(frozen=True, kw_only=True)
class RequiredCondition:
    """The item is missing a field its item type marks as required.

    It is rewritten into an `or` of one-type "field is empty" leaves before the query
    runs (`expand_field_scopes`), so neither adapter ever sees it. Required is advisory:
    nothing stops an item being saved without the value.
    """

    mode: Literal["missing"] = "missing"


@dataclass(frozen=True, kw_only=True)
class SourceLinkCondition:
    """The item is (`has`) or is not (`none`) linked to an outside source's record.

    With no `providers` any source counts; with some, a link to any of them. `every`
    asks instead for a link to every source the item's type uses, so `none` is an item
    still missing one; an item whose type uses no sources matches neither.
    """

    mode: Literal["has", "none"]
    providers: tuple[str, ...] = ()
    every: bool = False


@dataclass(frozen=True, kw_only=True)
class ManualTarget:
    """A manual collection, matched by its membership rows."""

    id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class EveryManualTarget:
    """Every manual collection of the caller's, as one test with no list of ids.

    It is what "in a collection" means for the manual ones, so the cost does not grow
    with how many collections a person has. Smart collections are still inlined one by
    one.
    """


@dataclass(frozen=True, kw_only=True)
class SmartTarget:
    """A smart collection, inlined as its stored filter (None means everything)."""

    id: uuid.UUID
    where: Group | None


@dataclass(frozen=True, kw_only=True)
class StaleTarget:
    """A collection that is gone, out of scope, cyclic or nested too deeply."""

    id: uuid.UUID


type CollectionTarget = ManualTarget | EveryManualTarget | SmartTarget | StaleTarget


@dataclass(frozen=True, kw_only=True)
class CollectionCondition:
    """The item is on any (`any`) or none (`none`) of these collections.

    With no `ids` it is every collection of the caller's: `any` is "in a collection" and
    `none` is "in no collection". Query preparation then looks the collections up.

    `targets` is not part of the wire form: query preparation fills it in with
    what each id turned out to be. Unprepared, nothing is a target and the
    condition matches nothing.
    """

    mode: Literal["any", "none"]
    ids: tuple[uuid.UUID, ...] = ()
    targets: tuple[CollectionTarget, ...] = ()

    @property
    def every(self) -> bool:
        """Whether it names no collection and so means all of the caller's."""
        return not self.ids

    def without_targets(self) -> bool:
        """What the condition matches when no target is live.

        A named collection that is gone matches nothing, so even `none` does not
        match. With every collection meant and none left, nothing is a collection,
        so `none` matches and `any` does not.
        """
        return self.every and self.mode == "none"


@dataclass(frozen=True, kw_only=True)
class ConnectionCondition:
    """The item has (`exists`), lacks (`none`) or is linked to a given item (`to`).

    A connection counts when it is live, matches `relationship` and `direction`
    (`out`: this item is the source), and its far item is live, in the caller's
    scope and satisfies `where`. `to` additionally needs the far item to be
    `item`. For a non-directional relationship either end matches.

    `depth` is how many hops of that relationship may lie between the two
    items; more than one needs a named relationship and a direction of `out`
    or `in`, and every item along the way must itself be live and in scope.

    `details` filters on the connection's own fields: field conditions naming the
    relationship, which one connection has to satisfy together with the rest.

    `count` turns `exists` or `to` into a count of the connections that
    qualify (`count_op`: at least, at most or exactly). With `same`, the count is
    taken per far item: some item is connected that many times.
    """

    mode: Literal["exists", "none", "to"]
    relationship: str | None
    direction: Literal["out", "in", "any"]
    item: uuid.UUID | None
    where: Group | None
    depth: int = 1
    details: Group | None = None
    count: int | None = None
    count_op: Literal["gte", "lte", "eq"] = "gte"
    same: bool = False


@dataclass(frozen=True, kw_only=True)
class DateCondition:
    """Compare the day an item was created, last updated or last edited by hand."""

    on: Literal["created", "updated", "edited"]
    op: str
    value: Operand


@dataclass(frozen=True, kw_only=True)
class FieldCondition:
    """Compare a field of one item type, of any item by key and kind, or by origin.

    Exactly one of `type`, `field_kind` and `origin` is set. `type` addresses a
    field of one item type. `field_kind` addresses field `key` of that kind on
    any item, from its type or its own overlay. `origin` addresses every type
    field copied from that saved field, so `key` is empty. `sub_key` addresses a
    table column.

    `field_kind` and `origin` are expanded into `type` leaves before resolution
    (`expand_field_scopes`); a `field_kind` leaf that remains afterwards stands
    for the item's own overlay, which has no table columns.
    """

    key: str
    op: str
    type: str | None = None
    field_kind: str | None = None
    origin: str | None = None
    value: Operand | None = None
    sub_key: str | None = None


type Condition = (
    TextCondition
    | DescriptionCondition
    | NameCondition
    | TypeCondition
    | FavouriteCondition
    | TagCondition
    | MediaCondition
    | SourcePictureCondition
    | SourceLinkCondition
    | RequiredCondition
    | CollectionCondition
    | ConnectionCondition
    | DateCondition
    | FieldCondition
)


@dataclass(frozen=True, kw_only=True)
class Group:
    """`and` / `or` over its children, or `not` over exactly one."""

    op: Literal["and", "or", "not"]
    children: tuple[Group | Condition, ...]


type _SortBy = Literal[
    "name",
    "created",
    "updated",
    "edited",
    "field",
    "connection_field",
    "linked_field",
    "distance",
    "relevance",
]


@dataclass(frozen=True, kw_only=True)
class SortKey:
    """One ordering key; nulls always sort last.

    `connection_field` orders items by a field (`key`) of their connections of a
    type (`type`, its subtypes included), at either end: the earliest value when
    ascending, the latest when descending, and an item with none sorts last.
    `linked_field` orders items the same way by a field (`key`) of the items at the
    other end of their connections of a type (`relationship`), when those items are
    of the type `type` or a subtype.
    `distance` orders by how far a location field is from `lat` and `lon`.
    `relevance` orders by how well an item's name and description match `q`, best
    first when descending (the direction it is given with unless said otherwise).
    """

    by: _SortBy
    dir: Literal["asc", "desc"] = "asc"
    type: str | None = None
    key: str | None = None
    relationship: str | None = None
    lat: float | None = None
    lon: float | None = None
    q: str | None = None


@dataclass(frozen=True, kw_only=True)
class Query:
    """A filter tree and an ordering. An empty ordering means creation order."""

    where: Group | None
    sort: tuple[SortKey, ...] = ()


type FieldKey = tuple[str, str, str | None]


@dataclass(frozen=True)
class QueryWarning:
    """A part of a query that no longer applies."""

    path: str
    message: str


@dataclass(frozen=True)
class FieldResolution:
    """Kinds of the fields that still exist, and what went stale."""

    kinds: dict[FieldKey, str]
    warnings: list[QueryWarning]
    stale: frozenset[FieldCondition] = frozenset()
    # The computed fields of each type the query reads one of, by type slug.
    computed: Mapping[str, ComputedFields] = field(default_factory=dict)


type SortValue = str | float | None


@dataclass(frozen=True, kw_only=True)
class Cursor:
    """Where a page ended: the last row's sort values and id."""

    sort_values: tuple[SortValue, ...]
    id: uuid.UUID


@dataclass(frozen=True, kw_only=True)
class SearchHit:
    """A matching node with the sort values the repository ordered it by."""

    node: Node
    sort_values: tuple[SortValue, ...]


@dataclass(frozen=True, kw_only=True)
class EdgeHit:
    """A matching connection with the sort values the repository ordered it by."""

    edge: Edge
    sort_values: tuple[SortValue, ...]


@dataclass(frozen=True, kw_only=True)
class RelationshipInfo:
    """A relationship type a connection names, with its subtypes.

    Naming a parent covers its subtypes, and each keeps its own direction.
    """

    slug: str
    directional: bool
    subtypes: tuple[RelationshipInfo, ...] = ()

    @property
    def members(self) -> tuple[RelationshipInfo, ...]:
        """The type itself, then its subtypes."""
        return (self, *self.subtypes)

    @property
    def followed(self) -> tuple[str, ...]:
        """The slugs a walk of several hops follows: those with a direction."""
        return tuple(m.slug for m in self.members if m.directional)

    def ends_at(
        self, side: Literal["out", "in"], direction: Literal["out", "in", "any"]
    ) -> tuple[str, ...]:
        """The slugs that count for an item at `side` of a connection.

        `out` is the source end. One with no direction counts at either end.
        """
        return tuple(
            m.slug
            for m in self.members
            if direction in ("any", side) or not m.directional
        )

    def counts(
        self,
        relationship: str,
        direction: Literal["out", "in", "any"],
        *,
        at_source: bool,
        at_target: bool,
    ) -> bool:
        """Whether a connection of type `relationship` counts for an item there."""
        return (at_source and relationship in self.ends_at("out", direction)) or (
            at_target and relationship in self.ends_at("in", direction)
        )


def edge_family(
    slug: str, relationships: Mapping[str, RelationshipInfo]
) -> tuple[str, ...]:
    """The connection type `slug` and its subtypes; just `slug` when it is not known."""
    info = relationships.get(slug)
    return (slug,) if info is None else tuple(m.slug for m in info.members)


@dataclass(frozen=True, kw_only=True)
class ResolvedQuery:
    """A query plus everything adapters need to evaluate it.

    `field_kinds` holds only fields that still exist. A field condition whose
    key is absent, or that is in `stale` (its field or a field it references
    is gone), matches nothing.

    `relationships` holds the live relationship types connection conditions name
    and `visible_items` the `to` items that exist in scope. A connection naming
    anything else is stale and matches nothing.

    `source_providers` names the sources that are turned on, for the conditions about a
    source's picture: a picture from a source that is off is not counted.

    `families` maps a parent item type to its subtypes. Type and field conditions are
    already widened to cover them; an ordering by a parent's field reads them too.
    """

    query: Query
    field_kinds: Mapping[FieldKey, str]
    search_exclusions: Mapping[str, Sequence[str]]
    today: date
    stale: frozenset[FieldCondition] = frozenset()
    # By item type, its computed fields when the query filters or sorts on one: such a
    # field is in `field_kinds` as the kind of value it gives and has no stored value.
    computed: Mapping[str, ComputedFields] = field(default_factory=dict)
    # Whose view the query is run for. A computed field that counts connections needs
    # it, so that only what the viewer can see is counted; without it such a count is
    # missing.
    scope: ContentFilter | None = None
    # The kinds and stale conditions of the connections' own fields, kept apart from
    # the items': an item type and a connection type may share a slug.
    detail_kinds: Mapping[FieldKey, str] = field(default_factory=dict)
    stale_details: frozenset[FieldCondition] = frozenset()
    relationships: Mapping[str, RelationshipInfo] = field(default_factory=dict)
    # The live connection types a sort by a connection's field names, kept apart from
    # `relationships` so naming one in a sort changes no condition. A sort naming a
    # type that is not here gives every item nothing to sort by.
    sort_relationships: Mapping[str, RelationshipInfo] = field(default_factory=dict)
    visible_items: frozenset[uuid.UUID] = frozenset()
    families: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    # The sources that are turned on, read only when a source picture condition needs
    # them; None leaves a match's source unchecked.
    source_providers: frozenset[str] | None = None
    # By item type, the sources an item of it is linked to when fully linked; only the
    # types that use any, and read only when a condition asks.
    required_sources: Mapping[str, frozenset[str]] = field(default_factory=dict)
    # The outlines of the saved areas conditions name; one that is not here is stale.
    areas: Mapping[uuid.UUID, Outline] = field(default_factory=dict)
    # By related step, the resolved `where` of each that has one. A step with a `where`
    # that is not here could not be resolved, so it reads as missing.
    related_wheres: Mapping[Related, ResolvedQuery] = field(default_factory=dict)


def walk_conditions(
    group: Group | None, path: str = "where"
) -> Iterator[tuple[str, Condition]]:
    """Yield every condition with its JSON path, depth first, in order."""
    if group is None:
        return
    for index, child in enumerate(group.children):
        child_path = f"{path}.children[{index}]"
        if isinstance(child, Group):
            yield from walk_conditions(child, child_path)
        else:
            yield child_path, child
            if isinstance(child, CollectionCondition):
                for number, target in enumerate(child.targets):
                    if isinstance(target, SmartTarget):
                        yield from walk_conditions(
                            target.where, f"{child_path}.in[{number}]"
                        )
            elif isinstance(child, ConnectionCondition):
                yield from walk_conditions(child.where, f"{child_path}.where")


def _encodable(raw: str) -> bool:
    """Whether `raw` is storable text: valid UTF-8 with no NUL character."""
    if "\x00" in raw:
        return False
    try:
        raw.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _finite(value: float) -> bool:
    """Whether `value` fits a float8: not NaN, infinite or out of range."""
    try:
        number = float(value)
    except OverflowError:
        return False
    return -_INF < number < _INF


def _string(raw: object, path: str, *, name: str) -> str:
    if (
        not isinstance(raw, str)
        or not 1 <= len(raw) <= MAX_TEXT_LENGTH
        or not _encodable(raw)
    ):
        msg = f"'{name}' must be text of 1 to {MAX_TEXT_LENGTH} characters."
        raise InvalidQueryError(msg, path=path)
    return raw


def _string_list(raw: object, path: str, *, name: str) -> tuple[str, ...]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LIST_LENGTH:
        msg = f"'{name}' must be a list of 1 to {MAX_LIST_LENGTH} texts."
        raise InvalidQueryError(msg, path=path)
    return tuple(_string(item, path, name=name) for item in raw)


def _relative(raw: object, path: str) -> RelativeDate:
    match = _REL.fullmatch(raw) if isinstance(raw, str) else None
    if match is None:
        msg = "Use a relative date like -30d."
        raise InvalidQueryError(msg, path=path)
    return RelativeDate(
        amount=int(match.group(1)),
        unit=cast("Literal['d', 'w', 'm', 'y']", match.group(2)),
    )


def _mapping_operand(raw: Mapping[object, object], path: str) -> Operand:
    keys = set(raw)
    if keys == {"rel"}:
        return _relative(raw["rel"], path)
    if keys == {"ref"}:
        return FieldReference(key=_string(raw["ref"], path, name="ref"))
    value = raw.get("value")
    if (
        keys == {"value", "currency"}
        and isinstance(value, int | float)
        and not isinstance(value, bool)
        and _finite(value)
    ):
        return Money(
            value=float(value),
            currency=_string(raw["currency"], path, name="currency"),
        )
    if keys == {"lat", "lon", "radius_m"}:
        return _near_point(raw, path)
    if keys == {"south", "west", "north", "east"}:
        return _box(raw, path)
    if keys == {"area"}:
        return _area(raw["area"], path)
    msg = "That is not a valid value."
    raise InvalidQueryError(msg, path=path)


def _area(raw: object, path: str) -> AreaRef:
    try:
        if isinstance(raw, str):
            return AreaRef(area=uuid.UUID(raw))
    except ValueError:
        pass
    msg = "'area' must be the id of a saved area."
    raise InvalidQueryError(msg, path=path)


def _degrees(raw: object, limit: float, path: str, *, name: str) -> float:
    if (
        isinstance(raw, bool)
        or not isinstance(raw, int | float)
        or not -limit <= raw <= limit
    ):
        msg = f"'{name}' must be a number from -{limit} to {limit}."
        raise InvalidQueryError(msg, path=path)
    return float(raw)


def _near_point(raw: Mapping[object, object], path: str) -> NearPoint:
    radius = raw["radius_m"]
    if (
        isinstance(radius, bool)
        or not isinstance(radius, int | float)
        or not 0 < radius <= MAX_RADIUS_M
    ):
        msg = "'radius_m' must be more than 0 and no farther than half way round."
        raise InvalidQueryError(msg, path=path)
    return NearPoint(
        lat=_degrees(raw["lat"], 90, path, name="lat"),
        lon=_degrees(raw["lon"], 180, path, name="lon"),
        radius_m=float(radius),
    )


def _box(raw: Mapping[object, object], path: str) -> Box:
    box = Box(
        south=_degrees(raw["south"], 90, path, name="south"),
        west=_degrees(raw["west"], 180, path, name="west"),
        north=_degrees(raw["north"], 90, path, name="north"),
        east=_degrees(raw["east"], 180, path, name="east"),
    )
    if box.south > box.north:
        msg = "'south' must not be north of 'north'."
        raise InvalidQueryError(msg, path=path)
    return box


def _operand(raw: object, path: str) -> Operand:
    if isinstance(raw, bool) or (isinstance(raw, int | float) and _finite(raw)):
        return raw
    if isinstance(raw, str):
        if len(raw) > MAX_TEXT_LENGTH:
            msg = "That value is too long."
            raise InvalidQueryError(msg, path=path)
        if not _encodable(raw):
            msg = "That is not a valid value."
            raise InvalidQueryError(msg, path=path)
        return raw
    if isinstance(raw, Mapping):
        return _mapping_operand(raw, path)
    msg = "That is not a valid value."
    raise InvalidQueryError(msg, path=path)


def _operand_list(raw: object, path: str, *, op: str) -> tuple[Operand, ...]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LIST_LENGTH:
        msg = f"'{op}' needs 1 to {MAX_LIST_LENGTH} values."
        raise InvalidQueryError(msg, path=path)
    return tuple(_operand(item, path) for item in raw)


def _value(op: str, data: Mapping[str, object], path: str) -> Operand | None:
    if op in _NO_VALUE:
        if "value" in data:
            msg = f"'{op}' takes no value."
            raise InvalidQueryError(msg, path=path)
        return None
    if "value" not in data:
        msg = f"'{op}' needs a value."
        raise InvalidQueryError(msg, path=path)
    raw = data["value"]
    if op == "between":
        if not isinstance(raw, list) or len(raw) != _BETWEEN_LENGTH:
            msg = "'between' needs [low, high]."
            raise InvalidQueryError(msg, path=path)
        return tuple(_operand(item, path) for item in raw)
    if op == "has" and not isinstance(raw, list):
        return (_operand(raw, path),)
    if op in {"in", "not_in", "has"}:
        return _operand_list(raw, path, op=op)
    return _single_value(op, raw, path)


def _single_value(op: str, raw: object, path: str) -> Operand:
    value = _operand(raw, path)
    shape = _PLACE_OPERANDS.get(op)
    if shape is not None and not isinstance(value, shape):
        msg = f"'{op}' needs a place."
        raise InvalidQueryError(msg, path=path)
    return value


def _text(data: Mapping[str, object], path: str) -> TextCondition:
    connections = data.get("connections", False)
    if not isinstance(connections, bool):
        raise InvalidQueryError("`connections` is true or false.", path=path)
    return TextCondition(
        q=_string(data.get("q"), path, name="q"), connections=connections
    )


def _description(data: Mapping[str, object], path: str) -> DescriptionCondition:
    op = data.get("op")
    if not isinstance(op, str) or op not in {"~", "empty", "not_empty"}:
        msg = "Use ~, empty or not_empty."
        raise InvalidQueryError(msg, path=path)
    typed = cast("Literal['~', 'empty', 'not_empty']", op)
    if op == "~":
        return DescriptionCondition(
            op=typed, value=_string(data.get("value"), path, name="value")
        )
    if "value" in data:
        msg = f"'{op}' takes no value."
        raise InvalidQueryError(msg, path=path)
    return DescriptionCondition(op=typed)


def _name(data: Mapping[str, object], path: str) -> NameCondition:
    op = data.get("op")
    if not isinstance(op, str) or op not in {"~", "="}:
        msg = "Use ~ or =."
        raise InvalidQueryError(msg, path=path)
    return NameCondition(
        op=cast("Literal['~', '=']", op),
        value=_string(data.get("value"), path, name="value"),
    )


def _mode(data: Mapping[str, object], path: str) -> Literal["any", "none"]:
    mode = data.get("mode", "any")
    if not isinstance(mode, str) or mode not in {"any", "none"}:
        msg = "'mode' must be any or none."
        raise InvalidQueryError(msg, path=path)
    return cast("Literal['any', 'none']", mode)


def _type(data: Mapping[str, object], path: str) -> TypeCondition:
    mode = _mode(data, path)
    if "in" not in data:
        return TypeCondition(mode=mode)
    return TypeCondition(slugs=_string_list(data.get("in"), path, name="in"), mode=mode)


def _favourite(data: Mapping[str, object], path: str) -> FavouriteCondition:
    value = data.get("value")
    if not isinstance(value, bool):
        msg = "'value' must be true or false."
        raise InvalidQueryError(msg, path=path)
    return FavouriteCondition(value=value)


def _tag(data: Mapping[str, object], path: str) -> TagCondition:
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in {"any", "all", "none"}:
        msg = "'mode' must be any, all or none."
        raise InvalidQueryError(msg, path=path)
    return TagCondition(
        mode=cast("Literal['any', 'all', 'none']", mode),
        tags=_string_list(data.get("tags"), path, name="tags"),
    )


def _media(data: Mapping[str, object], path: str) -> MediaCondition:
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in {"has", "none"}:
        msg = "'mode' must be has or none."
        raise InvalidQueryError(msg, path=path)
    kind = data.get("type")
    if kind is not None and (not isinstance(kind, str) or kind not in _MEDIA_TYPES):
        msg = "'type' must be image or document."
        raise InvalidQueryError(msg, path=path)
    field = data.get("field")
    if field is not None and (
        not isinstance(field, str) or _SET_KEY.fullmatch(field) is None
    ):
        msg = "'field' must be the key of a media field."
        raise InvalidQueryError(msg, path=path)
    cover = data.get("cover")
    if cover is not None and not isinstance(cover, bool):
        msg = "'cover' must be true or false."
        raise InvalidQueryError(msg, path=path)
    return MediaCondition(
        mode=cast("Literal['has', 'none']", mode),
        type=cast("Literal['image', 'document'] | None", kind),
        field=field,
        cover=cover,
    )


def _source_picture(data: Mapping[str, object], path: str) -> SourcePictureCondition:
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in {"has", "none"}:
        msg = "'mode' must be has or none."
        raise InvalidQueryError(msg, path=path)
    return SourcePictureCondition(mode=cast("Literal['has', 'none']", mode))


def _required(data: Mapping[str, object], path: str) -> RequiredCondition:
    if data.get("mode") != "missing":
        msg = "'mode' must be missing."
        raise InvalidQueryError(msg, path=path)
    return RequiredCondition()


def _source_link(data: Mapping[str, object], path: str) -> SourceLinkCondition:
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in {"has", "none"}:
        msg = "'mode' must be has or none."
        raise InvalidQueryError(msg, path=path)
    kind = cast("Literal['has', 'none']", mode)
    every = data.get("every", False)
    if not isinstance(every, bool):
        msg = "'every' must be true or false."
        raise InvalidQueryError(msg, path=path)
    if "in" not in data:
        return SourceLinkCondition(mode=kind, every=every)
    raw = data["in"]
    if every:
        msg = "Give 'in' or 'every', not both."
        raise InvalidQueryError(msg, path=path)
    if (
        not isinstance(raw, list)
        or not 1 <= len(raw) <= MAX_LIST_LENGTH
        or not all(isinstance(k, str) and 0 < len(k) <= MAX_TEXT_LENGTH for k in raw)
    ):
        msg = f"'in' must list 1 to {MAX_LIST_LENGTH} sources."
        raise InvalidQueryError(msg, path=path)
    return SourceLinkCondition(mode=kind, providers=tuple(dict.fromkeys(raw)))


def _collection_id(raw: object, path: str) -> uuid.UUID:
    try:
        if isinstance(raw, str):
            return uuid.UUID(raw)
    except ValueError:
        pass
    msg = "'in' must list collection ids."
    raise InvalidQueryError(msg, path=path)


def _collection(data: Mapping[str, object], path: str) -> CollectionCondition:
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in {"any", "none"}:
        msg = "'mode' must be any or none."
        raise InvalidQueryError(msg, path=path)
    kind = cast("Literal['any', 'none']", mode)
    if "in" not in data:
        return CollectionCondition(mode=kind)
    raw = data["in"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_LIST_LENGTH:
        msg = f"'in' must be a list of 1 to {MAX_LIST_LENGTH} collection ids."
        raise InvalidQueryError(msg, path=path)
    return CollectionCondition(
        mode=kind, ids=tuple(_collection_id(item, path) for item in raw)
    )


def _check_details(
    group: Group, relationship: str | None, depth: int, path: str
) -> None:
    """Reject anything but conditions on the named connection type's fields."""
    if relationship is None:
        msg = "Choose a connection type to filter on its details."
        raise InvalidQueryError(msg, path=path)
    if depth > 1:
        msg = "A connection's details can only be filtered one step away."
        raise InvalidQueryError(msg, path=path)
    for child_path, condition in walk_conditions(group, path):
        if not isinstance(condition, FieldCondition) or condition.type != relationship:
            msg = "A connection's details are filtered by its own fields."
            raise InvalidQueryError(msg, path=child_path)


def _connection(
    data: Mapping[str, object],
    path: str,
    where: Group | None,
    details: Group | None,
) -> ConnectionCondition:
    """Parse a connection; `where` is its already parsed far-end filter."""
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in {"exists", "none", "to"}:
        msg = "'mode' must be exists, none or to."
        raise InvalidQueryError(msg, path=path)
    direction = data.get("direction", "any")
    if not isinstance(direction, str) or direction not in {"out", "in", "any"}:
        msg = "'direction' must be out, in or any."
        raise InvalidQueryError(msg, path=path)
    relationship = data.get("relationship")
    item = data.get("item")
    if mode == "to":
        if where is not None:
            msg = "A connection to an item takes no 'where'."
            raise InvalidQueryError(msg, path=path)
        item_id = _item_id(item, path)
    elif item is not None:
        msg = f"'{mode}' takes no 'item'."
        raise InvalidQueryError(msg, path=path)
    else:
        item_id = None
    named = (
        None
        if relationship is None
        else _string(relationship, path, name="relationship")
    )
    depth = _depth(data, path, relationship=named, direction=direction)
    if details is not None:
        _check_details(details, named, depth, f"{path}.details")
    count, count_op, same = _count(data, path, mode=mode, depth=depth)
    return ConnectionCondition(
        mode=cast("Literal['exists', 'none', 'to']", mode),
        relationship=named,
        direction=cast("Literal['out', 'in', 'any']", direction),
        item=item_id,
        where=where,
        depth=depth,
        details=details,
        count=count,
        count_op=count_op,
        same=same,
    )


def _count(
    data: Mapping[str, object], path: str, *, mode: str, depth: int
) -> tuple[int | None, Literal["gte", "lte", "eq"], bool]:
    """Parse `count`, `count_op` and `same`; counting needs one step and a match."""
    raw = data.get("count")
    op = data.get("count_op", "gte")
    same = data.get("same", False)
    if raw is None:
        if "count_op" in data or "same" in data:
            msg = "'count_op' and 'same' need a 'count'."
            raise InvalidQueryError(msg, path=path)
        return None, "gte", False
    if isinstance(raw, bool) or not isinstance(raw, int) or not 0 <= raw <= _MAX_COUNT:
        msg = f"'count' must be a whole number from 0 to {_MAX_COUNT}."
        raise InvalidQueryError(msg, path=path)
    if not isinstance(op, str) or op not in {"gte", "lte", "eq"}:
        msg = "'count_op' must be gte, lte or eq."
        raise InvalidQueryError(msg, path=path)
    if not isinstance(same, bool):
        msg = "'same' is true or false."
        raise InvalidQueryError(msg, path=path)
    if mode == "none" or depth > 1:
        msg = "A count needs a connection one step away, not an absent one."
        raise InvalidQueryError(msg, path=path)
    if same and (mode == "to" or raw < 1):
        msg = "Connections to the same item need a count of at least 1, and no item."
        raise InvalidQueryError(msg, path=path)
    return raw, cast("Literal['gte', 'lte', 'eq']", op), same


def _depth(
    data: Mapping[str, object],
    path: str,
    *,
    relationship: str | None,
    direction: str,
) -> int:
    """Parse a connection's `depth`; several hops need a relationship and a side."""
    raw = data.get("depth", 1)
    if isinstance(raw, bool) or not isinstance(raw, int):
        msg = "'depth' must be a whole number."
        raise InvalidQueryError(msg, path=path)
    try:
        depth = check_depth(raw)
    except InvalidReachDepthError as error:
        raise InvalidQueryError(str(error), path=path) from error
    if depth > 1 and (relationship is None or direction == "any"):
        msg = "More than one step needs a connection type and a direction of out or in."
        raise InvalidQueryError(msg, path=path)
    return depth


def _item_id(raw: object, path: str) -> uuid.UUID:
    try:
        if isinstance(raw, str):
            return uuid.UUID(raw)
    except ValueError:
        pass
    msg = "'item' must be an item id."
    raise InvalidQueryError(msg, path=path)


def _date(data: Mapping[str, object], path: str) -> DateCondition:
    on = data.get("on")
    op = data.get("op")
    if (
        not isinstance(on, str)
        or on not in {"created", "updated", "edited"}
        or not isinstance(op, str)
        or op not in _DATE_OPERATORS
    ):
        msg = "Use on: created, updated or edited with a comparison."
        raise InvalidQueryError(msg, path=path)
    value = _value(op, data, path)
    return DateCondition(
        on=cast("Literal['created', 'updated', 'edited']", on),
        op=op,
        value=cast("Operand", value),
    )


def _has_reference(value: Operand | None) -> bool:
    items = value if isinstance(value, tuple) else (value,)
    return any(isinstance(item, FieldReference) for item in items)


def _field(data: Mapping[str, object], path: str) -> FieldCondition:
    op = data.get("op")
    if not isinstance(op, str) or op not in _OPERATORS:
        msg = "Unknown operator."
        raise InvalidQueryError(msg, path=path)
    named = [name for name in _FIELD_SCOPES if data.get(name) is not None]
    if len(named) != 1:
        msg = "Name one of an item type, a field kind or a saved field."
        raise InvalidQueryError(msg, path=path)
    scope = named[0]
    sub_key = data.get("sub_key")
    value = _value(op, data, path)
    if scope != "type" and _has_reference(value):
        msg = "Only a field of one item type can be compared with a field."
        raise InvalidQueryError(msg, path=path)
    if scope == "origin":
        if data.get("key") is not None:
            msg = "A saved field names no key."
            raise InvalidQueryError(msg, path=path)
        key = ""
    else:
        key = _string(data.get("key"), path, name="key")
    return FieldCondition(
        type=_string(data["type"], path, name="type") if scope == "type" else None,
        field_kind=(
            _string(data["field_kind"], path, name="field_kind")
            if scope == "field_kind"
            else None
        ),
        origin=(
            _string(data["origin"], path, name="origin") if scope == "origin" else None
        ),
        key=key,
        sub_key=None if sub_key is None else _string(sub_key, path, name="sub_key"),
        op=op,
        value=value,
    )


_FIELD_SCOPES: Final = ("type", "field_kind", "origin")


_CONDITION_KEYS: Final[Mapping[str, frozenset[str]]] = {
    "text": frozenset({"kind", "q", "connections"}),
    "description": frozenset({"kind", "op", "value"}),
    "name": frozenset({"kind", "op", "value"}),
    "type": frozenset({"kind", "mode", "in"}),
    "favourite": frozenset({"kind", "value"}),
    "tag": frozenset({"kind", "mode", "tags"}),
    "media": frozenset({"kind", "mode", "type", "field", "cover"}),
    "source_picture": frozenset({"kind", "mode"}),
    "source_link": frozenset({"kind", "mode", "in", "every"}),
    "required": frozenset({"kind", "mode"}),
    "collection": frozenset({"kind", "mode", "in"}),
    "connection": frozenset(
        {
            "kind",
            "mode",
            "relationship",
            "direction",
            "item",
            "where",
            "depth",
            "details",
            "count",
            "count_op",
            "same",
        }
    ),
    "date": frozenset({"kind", "on", "op", "value"}),
    "field": frozenset(
        {"kind", "type", "field_kind", "origin", "key", "sub_key", "op", "value"}
    ),
}
_GROUP_KEYS: Final = frozenset({"op", "children"})
_QUERY_KEYS: Final = frozenset({"v", "where", "sort"})
_SORT_KEYS: Final = frozenset({"by", "dir"})
_FIELD_SORT_KEYS: Final = _SORT_KEYS | {"type", "key"}
_DISTANCE_SORT_KEYS: Final = _FIELD_SORT_KEYS | {"lat", "lon"}
_RELEVANCE_SORT_KEYS: Final = _SORT_KEYS | {"q"}
_SORT_KEYS_BY: Final = {
    "field": _FIELD_SORT_KEYS,
    "connection_field": _FIELD_SORT_KEYS,
    "linked_field": _FIELD_SORT_KEYS | {"relationship"},
    "distance": _DISTANCE_SORT_KEYS,
    "relevance": _RELEVANCE_SORT_KEYS,
}


def _only_known(data: Mapping[str, object], allowed: frozenset[str], path: str) -> None:
    """Reject keys outside `allowed`, so a stored query holds only the grammar."""
    unknown = sorted(str(key) for key in data if key not in allowed)
    if unknown:
        names = ", ".join(f"'{name}'" for name in unknown)
        msg = f"Unknown {'key' if len(unknown) == 1 else 'keys'}: {names}."
        raise InvalidQueryError(msg, path=path)


_CONDITION_PARSERS: Final[
    Mapping[str, Callable[[Mapping[str, object], str], Condition]]
] = {
    "text": _text,
    "description": _description,
    "name": _name,
    "type": _type,
    "favourite": _favourite,
    "tag": _tag,
    "media": _media,
    "source_picture": _source_picture,
    "source_link": _source_link,
    "required": _required,
    "collection": _collection,
    "date": _date,
    "field": _field,
}


def _sort_key(item: object, path: str) -> SortKey:
    by = item.get("by") if isinstance(item, Mapping) else None
    if not isinstance(item, Mapping) or not isinstance(by, str) or by not in _SORT_BYS:
        msg = (
            "Sort by name, created, updated, field, connection_field, linked_field, "
            + "distance or relevance."
        )
        raise InvalidQueryError(msg, path=path)
    # What matches best comes first unless asked otherwise.
    direction = item.get("dir", "desc" if by == "relevance" else "asc")
    if not isinstance(direction, str) or direction not in {"asc", "desc"}:
        msg = "'dir' must be asc or desc."
        raise InvalidQueryError(msg, path=path)
    _only_known(item, _SORT_KEYS_BY.get(by, _SORT_KEYS), path)
    by = cast("_SortBy", item["by"])
    direction = cast("Literal['asc', 'desc']", direction)
    if by == "relevance":
        return SortKey(by=by, dir=direction, q=_string(item.get("q"), path, name="q"))
    if by not in _SORT_KEYS_BY:
        return SortKey(by=by, dir=direction)
    field = SortKey(
        by=by,
        dir=direction,
        type=_string(item.get("type"), path, name="type"),
        key=_string(item.get("key"), path, name="key"),
    )
    if by in {"field", "connection_field"}:
        return field
    if by == "linked_field":
        return replace(
            field,
            relationship=_string(item.get("relationship"), path, name="relationship"),
        )
    return replace(
        field,
        lat=_degrees(item.get("lat"), 90, path, name="lat"),
        lon=_degrees(item.get("lon"), 180, path, name="lon"),
    )


def _sort(raw: object) -> tuple[SortKey, ...]:
    if not isinstance(raw, list) or len(raw) > MAX_SORT_KEYS:
        msg = f"Sort by up to {MAX_SORT_KEYS} keys."
        raise InvalidQueryError(msg, path="sort")
    return tuple(_sort_key(item, f"sort[{index}]") for index, item in enumerate(raw))


class _Parser:
    def __init__(self) -> None:
        self._conditions = 0
        self._far_end = False

    def group(self, data: object, path: str, depth: int) -> Group:
        if depth > MAX_DEPTH:
            msg = f"Groups can be nested up to {MAX_DEPTH} deep."
            raise InvalidQueryError(msg, path=path)
        if not isinstance(data, Mapping) or data.get("op") not in _GROUP_OPS:
            msg = "Expected a group (and, or, not)."
            raise InvalidQueryError(msg, path=path)
        _only_known(data, _GROUP_KEYS, path)
        children = data.get("children")
        if not isinstance(children, list) or not children:
            msg = "A group needs at least one child."
            raise InvalidQueryError(msg, path=path)
        if data["op"] == "not" and len(children) != 1:
            msg = "'not' takes exactly one child."
            raise InvalidQueryError(msg, path=path)
        return Group(
            op=cast("Literal['and', 'or', 'not']", data["op"]),
            children=tuple(
                self.child(child, f"{path}.children[{index}]", depth)
                for index, child in enumerate(children)
            ),
        )

    def child(self, data: object, path: str, depth: int) -> Group | Condition:
        if isinstance(data, Mapping) and "kind" not in data:
            return self.group(data, path, depth + 1)
        return self.condition(data, path)

    def condition(self, data: object, path: str) -> Condition:
        self._conditions += 1
        if self._conditions > MAX_CONDITIONS:
            msg = f"A query can have up to {MAX_CONDITIONS} conditions."
            raise InvalidQueryError(msg, path=path)
        if not isinstance(data, Mapping):
            msg = "Expected a condition."
            raise InvalidQueryError(msg, path=path)
        kind = data.get("kind")
        parser = _CONDITION_PARSERS.get(kind) if isinstance(kind, str) else None
        if parser is None and kind != "connection":
            msg = "Unknown condition kind."
            raise InvalidQueryError(msg, path=path)
        _only_known(data, _CONDITION_KEYS[cast("str", kind)], path)
        if parser is None:
            return self.connection(data, path)
        return parser(data, path)

    def connection(self, data: Mapping[str, object], path: str) -> ConnectionCondition:
        if self._far_end:
            msg = "A filter on the far item cannot hold another connection."
            raise InvalidQueryError(msg, path=path)
        raw = data.get("where")
        where = None
        if raw is not None:
            self._far_end = True
            try:
                where = self.group(raw, f"{path}.where", 1)
            finally:
                self._far_end = False
        raw = data.get("details")
        details = None if raw is None else self.group(raw, f"{path}.details", 1)
        return _connection(data, path, where, details)


def parse_query(data: object) -> Query:
    """Parse a query from its JSON form.

    Raises:
        InvalidQueryError: If the shape, a limit or a value is wrong; the error
            carries the JSON path of the first problem.
    """
    if not isinstance(data, Mapping):
        msg = "The query must be an object."
        raise InvalidQueryError(msg)
    version = data.get("v")
    if isinstance(version, bool) or version != QUERY_VERSION:
        msg = f"Unsupported query version; expected {QUERY_VERSION}."
        raise InvalidQueryError(msg, path="v")
    _only_known(data, _QUERY_KEYS, "")
    parser = _Parser()
    raw_where = data.get("where")
    where = None if raw_where is None else parser.group(raw_where, "where", 1)
    return Query(where=where, sort=_sort(data.get("sort", [])))


def parse_related_where(step: Related) -> Group:
    """Return the condition group of a related step's `where`.

    It holds the conditions of one item, so, as for a filter on a connection's far
    item, none of them may be about that item's own connections.

    Raises:
        InvalidQueryError: If the step has no `where`, or it is not a valid group.
    """
    parser = _Parser()
    parser._far_end = True
    return parser.group(where_json(step), "where", 1)


@dataclass(frozen=True, kw_only=True)
class ItemFieldUse:
    """A per-item field in use: its key and kind, a label and how many items."""

    key: str
    kind: str
    label: str
    count: int


@dataclass(frozen=True, kw_only=True)
class TypeCount:
    """How many live items have an item type; `type` is `None` for untyped items."""

    type: str | None
    count: int


def _retype(group: Any, old: str, new: str) -> Any:  # noqa: ANN401
    """Return a connection's details naming `new` where they named `old`."""
    if isinstance(group, list):
        return [_retype(part, old, new) for part in group]
    if not isinstance(group, dict):
        return group
    copied = {k: _retype(v, old, new) for k, v in group.items()}
    if copied.get("kind") == "field" and copied.get("type") == old:
        copied["type"] = new
    return copied


def _retype_measure(measure: dict[str, Any], old: str, new: str) -> None:
    """Point a total of connections' fields at `new` where they named `old`."""
    if measure.get("type") == old:
        measure["type"] = new
    place = measure.get("of")
    if isinstance(place, dict) and place.get("type") == old:
        measure["of"] = {**place, "type": new}


def rename_connection_search(stored: Any, old: str, new: str) -> Any:  # noqa: ANN401
    """Return a stored search over connections naming `new` where it named `old`.

    A connection type's name is in a type condition, a field condition and a sort
    on a field or a distance; everything else is left as it was.
    """
    if isinstance(stored, list):
        return [rename_connection_search(part, old, new) for part in stored]
    if not isinstance(stored, dict):
        return stored
    copied = {k: rename_connection_search(v, old, new) for k, v in stored.items()}
    named = copied.get("kind") == "field" or copied.get("by") in ("field", "distance")
    if named and copied.get("type") == old:
        copied["type"] = new
    if copied.get("kind") == "type" and isinstance(copied.get("in"), list):
        copied["in"] = [new if slug == old else slug for slug in copied["in"]]
    return copied


def rename_relationship(stored: Any, old: str, new: str) -> Any:  # noqa: ANN401
    """Return stored search JSON naming `new` wherever it followed `old`.

    A connection condition, a grouping by related items, a total of connections'
    fields and a sort by a connection's field name a relationship; everything else
    is left as it was.
    """
    if isinstance(stored, list):
        return [rename_relationship(part, old, new) for part in stored]
    if not isinstance(stored, dict):
        return stored
    copied = {k: rename_relationship(v, old, new) for k, v in stored.items()}
    if copied.get("on") == "connections":
        _retype_measure(copied, old, new)
    if copied.get("by") == "connection_field" and copied.get("type") == old:
        copied["type"] = new
    if copied.get("by") == "linked_field" and copied.get("relationship") == old:
        copied["relationship"] = new
    follows = copied.get("kind") == "connection" or copied.get("by") == "related"
    if follows and copied.get("relationship") == old:
        copied["relationship"] = new
        if "details" in copied:
            copied["details"] = _retype(copied["details"], old, new)
    return copied
