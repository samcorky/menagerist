"""The typed expression a computed field is defined by.

An expression is a tree: a literal, a field of the item, or a call of a registered
function on other expressions. It is plain JSON on the wire (`{"v": 1, "expr": ...}`),
and `parse_expression` turns that into frozen dataclasses, rejecting anything
malformed with the path of the problem. The tree carries a version, so a text form
can be added later without changing what is stored.

`check_types` finds the type an expression gives, or says where it does not fit. It
reads no values: evaluating an expression is the job of the evaluators, which are
adapters, so the rules here are the ones both of them rely on.

Missing values: any input may be missing (a field the item leaves empty). A call whose
function `propagates_missing` gives a missing result when any argument is missing; one
that does not (a fallback, a check for a missing value) decides for itself. A missing
value is never an error and never a wrong guess such as zero or an empty text.
"""

import math
import re
import typing
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Final, cast

from app.shared_kernel.errors import ValidationError
from app.shared_kernel.field_shapes import PARTIAL_DATE_PATTERN

VERSION: Final = 1
MAX_DEPTH: Final = 10
MAX_NODES: Final = 100
MAX_KEY_LENGTH: Final = 200
# The most parts (objects, lists and values) a related step's `where` may have.
MAX_WHERE_PARTS: Final = 500
DIRECTIONS: Final = ("out", "in", "any")
_PARTIAL_DATE: Final = re.compile(PARTIAL_DATE_PATTERN)
# A date written to the day has two dashes; a year or a year and month fewer.
_DAY_DASHES: Final = 2

type LiteralValue = str | int | float | bool
type Frozen = FrozenObject | tuple[Frozen, ...] | str | int | float | bool | None
type Direction = typing.Literal["out", "in", "any"]
type On = typing.Literal["item", "connection"]


@dataclass(frozen=True, slots=True)
class FrozenObject:
    """A JSON object kept hashable: its pairs, in key order."""

    pairs: tuple[tuple[str, Frozen], ...]


class InvalidExpressionError(ValidationError):
    """Raised when an expression is malformed or its types do not fit."""

    def __init__(self, message: str, *, path: str = "") -> None:
        super().__init__(f"{path}: {message}" if path else message)
        self.path = path


class ValueType(StrEnum):
    """The kinds of value an expression works with."""

    NUMBER = "number"
    TEXT = "text"
    DATE = "date"
    PARTIAL_DATE = "partialdate"
    BOOLEAN = "boolean"
    MONEY = "money"


# What a related step can work out, and the types of field each can read (a count reads
# none). A sum or an average is of numbers; the lowest and highest also of whole dates.
RELATED_FUNCTIONS: Final[Mapping[str, frozenset[ValueType]]] = {
    "count": frozenset(),
    "sum": frozenset({ValueType.NUMBER}),
    "avg": frozenset({ValueType.NUMBER}),
    "min": frozenset({ValueType.NUMBER, ValueType.DATE}),
    "max": frozenset({ValueType.NUMBER, ValueType.DATE}),
}
ONS: Final = ("item", "connection")
# The places a sum, average, lowest or highest is rounded to, as in the aggregates.
RELATED_PLACES: Final = 6

# The type each field kind gives; a kind not here cannot be used in an expression yet.
_FIELD_KINDS: Final[Mapping[str, ValueType]] = {
    "number": ValueType.NUMBER,
    "boolean": ValueType.BOOLEAN,
    "date": ValueType.DATE,
    "partialdate": ValueType.PARTIAL_DATE,
    "money": ValueType.MONEY,
    "text": ValueType.TEXT,
    "longtext": ValueType.TEXT,
    "choice": ValueType.TEXT,
    "url": ValueType.TEXT,
    "email": ValueType.TEXT,
    "phone": ValueType.TEXT,
}


def field_value_type(kind: str) -> ValueType | None:
    """Return the type a field of `kind` gives, or None if expressions cannot use it."""
    return _FIELD_KINDS.get(kind)


def fits(expected: ValueType, actual: ValueType) -> bool:
    """Return whether a value of type `actual` may be given where `expected` is asked.

    A full date is a partial date with every part written, so it fits; the other way
    round it does not, as a year alone is not a day.
    """
    return actual is expected or (
        expected is ValueType.PARTIAL_DATE and actual is ValueType.DATE
    )


@dataclass(frozen=True, kw_only=True)
class Signature:
    """What a function takes and gives; the registry maps its name to this."""

    name: str
    params: tuple[ValueType, ...]
    result: ValueType
    propagates_missing: bool = True


@dataclass(frozen=True, kw_only=True)
class Literal:
    """A value written in the expression itself."""

    type: ValueType
    value: LiteralValue


@dataclass(frozen=True, kw_only=True)
class FieldRef:
    """A field of the item the expression is worked out for."""

    key: str


@dataclass(frozen=True, kw_only=True)
class Call:
    """A registered function applied to arguments."""

    function: str
    args: tuple["Node", ...]


@dataclass(frozen=True, kw_only=True)
class Related:
    """A value worked out from the items connected to this one.

    `count` is how many live connections of `relationship` (and its subtypes) the item
    has in the direction asked, to items the viewer can see. A connection counts once
    however the item is at its ends. A relationship that no longer exists counts none.

    `sum`, `avg`, `min` and `max` read the field `key` of each of those far items (or,
    with `on` the `connection`, of each connection) as a value of type `result`, and
    leave out any that has none or holds another shape. With nothing left the result is
    missing, never zero.

    `where` narrows the far items to those a search condition holds for (the JSON of a
    smart collection's condition group, kept frozen with its keys sorted so that the
    step is hashable and equal steps are equal; `where_json` gives the JSON back). It is
    read only on the item, never the connection, and parsed with the query language
    (`parse_related_where` in `query`), which this module cannot import.
    """

    function: str
    relationship: str
    direction: Direction
    on: On = "item"
    key: str | None = None
    result: ValueType | None = None
    where: Frozen | None = None

    @property
    def type(self) -> ValueType:
        """The type of value the step gives."""
        return self.result or ValueType.NUMBER


type Node = Literal | FieldRef | Call | Related


@dataclass(frozen=True, kw_only=True)
class Expression:
    """A versioned expression tree."""

    version: int = VERSION
    root: Node


@dataclass(frozen=True, kw_only=True)
class ComputedFields:
    """What an item type's expressions read and what they give.

    `fields` is the type of every field an expression can read, a computed field by the
    type it gives. `computed` lists the live computed fields in schema order, and
    `expressions` has the ones whose stored definition still checks against `fields`;
    one that no longer does (a field it read has gone) has none and reads as missing.
    """

    fields: Mapping[str, ValueType]
    computed: tuple[str, ...]
    expressions: Mapping[str, Expression]


def parse_expression(raw: object) -> Expression:
    """Return the expression `raw` (its JSON form) describes.

    Raises:
        InvalidExpressionError: it is malformed, too deep or too large.
    """
    if not isinstance(raw, Mapping):
        raise InvalidExpressionError("an expression is an object")
    body = cast("Mapping[str, object]", raw)
    if body.get("v") != VERSION:
        raise InvalidExpressionError(
            f"version {VERSION} is the only one known", path="v"
        )
    if set(body) - {"v", "expr"} or "expr" not in body:
        raise InvalidExpressionError("holds `v` and `expr` only")
    count = [0]
    return Expression(version=VERSION, root=_parse_node(body["expr"], "expr", 1, count))


def to_json(expression: Expression) -> dict[str, object]:
    """Return the JSON form of `expression`, the inverse of `parse_expression`."""
    return {"v": expression.version, "expr": _node_json(expression.root)}


def check_types(
    expression: Expression,
    *,
    fields: Mapping[str, ValueType],
    functions: Mapping[str, Signature],
) -> ValueType:
    """Return the type `expression` gives.

    Args:
        expression: what to check.
        fields: the type of each field of the item type, by key.
        functions: the registry of functions, by name.

    Raises:
        InvalidExpressionError: a field or function is unknown, or a function is
            given the wrong number or types of arguments.
    """
    return _check(expression.root, "expr", fields, functions)


def field_keys(expression: Expression) -> frozenset[str]:
    """Return the keys of every field `expression` reads."""
    return frozenset(_keys(expression.root))


def find_cycle(reads: Mapping[str, frozenset[str]]) -> list[str] | None:
    """Return a loop among computed fields, or None when there is none.

    `reads` maps each computed field's key to the keys its expression reads. The loop
    is the keys in order with the first repeated at the end (`a`, `b`, `a`); a field
    that reads itself is a loop of one.
    """
    done: set[str] = set()

    def visit(key: str, trail: list[str]) -> list[str] | None:
        if key in trail:
            return [*trail[trail.index(key) :], key]
        if key in done or key not in reads:
            return None
        for read in sorted(reads[key]):
            if (found := visit(read, [*trail, key])) is not None:
                return found
        done.add(key)
        return None

    for key in sorted(reads):
        if (found := visit(key, [])) is not None:
            return found
    return None


def _keys(node: Node) -> list[str]:
    if isinstance(node, Literal):
        return []
    if isinstance(node, FieldRef):
        return [node.key]
    if isinstance(node, Related):
        return []
    return [key for arg in node.args for key in _keys(arg)]


def related_steps(expression: Expression) -> frozenset[Related]:
    """Return every related step in `expression`."""
    return frozenset(_related(expression.root))


def _related(node: Node) -> list[Related]:
    if isinstance(node, Related):
        return [node]
    if isinstance(node, Call):
        return [step for arg in node.args for step in _related(arg)]
    return []


def _check(
    node: Node,
    path: str,
    fields: Mapping[str, ValueType],
    functions: Mapping[str, Signature],
) -> ValueType:
    if isinstance(node, Literal):
        return node.type
    if isinstance(node, FieldRef):
        if node.key not in fields:
            raise InvalidExpressionError(f"no field `{node.key}`", path=path)
        return fields[node.key]
    if isinstance(node, Related):
        return node.type
    return _check_call(node, path, fields, functions)


def _check_call(
    node: Call,
    path: str,
    fields: Mapping[str, ValueType],
    functions: Mapping[str, Signature],
) -> ValueType:
    signature = functions.get(node.function)
    if signature is None:
        raise InvalidExpressionError(f"no function `{node.function}`", path=path)
    if len(node.args) != len(signature.params):
        raise InvalidExpressionError(
            f"`{node.function}` takes {len(signature.params)} arguments, not "
            + str(len(node.args)),
            path=path,
        )
    for index, (arg, expected) in enumerate(
        zip(node.args, signature.params, strict=True)
    ):
        arg_path = f"{path}.args[{index}]"
        actual = _check(arg, arg_path, fields, functions)
        if not fits(expected, actual):
            raise InvalidExpressionError(
                f"`{node.function}` needs {expected.value} here, not {actual.value}",
                path=arg_path,
            )
    return signature.result


def _parse_node(raw: object, path: str, depth: int, count: list[int]) -> Node:
    if depth > MAX_DEPTH:
        raise InvalidExpressionError(f"nests more than {MAX_DEPTH} deep", path=path)
    count[0] += 1
    if count[0] > MAX_NODES:
        raise InvalidExpressionError(f"has more than {MAX_NODES} parts", path=path)
    if not isinstance(raw, Mapping):
        raise InvalidExpressionError("a part is an object", path=path)
    body = cast("Mapping[str, object]", raw)
    op = body.get("op")
    if op == "literal":
        return _parse_literal(body, path)
    if op == "field":
        return _parse_field(body, path)
    if op == "call":
        return _parse_call(body, path, depth, count)
    if op == "related":
        return _parse_related(body, path)
    raise InvalidExpressionError("`op` is literal, field, call or related", path=path)


def _only(body: Mapping[str, object], allowed: set[str], path: str) -> None:
    extra = set(body) - allowed
    if extra:
        raise InvalidExpressionError(f"does not take `{sorted(extra)[0]}`", path=path)


def _parse_literal(body: Mapping[str, object], path: str) -> Literal:
    _only(body, {"op", "type", "value"}, path)
    try:
        kind = ValueType(str(body.get("type")))
    except ValueError:
        raise InvalidExpressionError("`type` is not a known type", path=path) from None
    value = body.get("value")
    if not _literal_fits(kind, value):
        raise InvalidExpressionError(f"`value` is not a {kind.value}", path=path)
    return Literal(type=kind, value=cast("LiteralValue", value))


def _literal_fits(kind: ValueType, value: object) -> bool:
    match kind:
        case ValueType.NUMBER:
            return (
                isinstance(value, int | float)
                and not isinstance(value, bool)
                and math.isfinite(value)
            )
        case ValueType.TEXT:
            return isinstance(value, str)
        case ValueType.BOOLEAN:
            return isinstance(value, bool)
        case ValueType.DATE:
            return isinstance(value, str) and _is_date(value)
        case ValueType.PARTIAL_DATE:
            return isinstance(value, str) and _is_partial_date(value)
        case _:
            # Money: an amount needs a currency, so it comes from a field.
            return False


def _is_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return value.count("-") == _DAY_DASHES


def _is_partial_date(value: str) -> bool:
    if not _PARTIAL_DATE.fullmatch(value):
        return False
    return value.count("-") < _DAY_DASHES or _is_date(value)


def _parse_field(body: Mapping[str, object], path: str) -> FieldRef:
    _only(body, {"op", "key"}, path)
    key = body.get("key")
    if not isinstance(key, str) or not key or len(key) > MAX_KEY_LENGTH:
        raise InvalidExpressionError("`key` is the key of a field", path=path)
    return FieldRef(key=key)


def _parse_related(body: Mapping[str, object], path: str) -> Related:
    _only(
        body,
        {"op", "fn", "relationship", "direction", "on", "key", "result", "where"},
        path,
    )
    function = body.get("fn")
    if function not in RELATED_FUNCTIONS:
        raise InvalidExpressionError(
            f"`fn` is one of {', '.join(RELATED_FUNCTIONS)}", path=path
        )
    reads = RELATED_FUNCTIONS[cast("str", function)]
    relationship = body.get("relationship")
    if (
        not isinstance(relationship, str)
        or not relationship
        or len(relationship) > MAX_KEY_LENGTH
    ):
        raise InvalidExpressionError(
            "`relationship` is the slug of a connection type", path=path
        )
    direction = body.get("direction")
    if direction not in DIRECTIONS:
        raise InvalidExpressionError("`direction` is out, in or any", path=path)
    where = _related_where(body, path)
    if not reads:
        if {"on", "key", "result"} & set(body):
            raise InvalidExpressionError("a count reads no field", path=path)
        return Related(
            function=cast("str", function),
            relationship=relationship,
            direction=direction,
            where=where,
        )
    step = Related(
        function=cast("str", function),
        relationship=relationship,
        direction=direction,
        on=_related_on(body, path),
        key=_related_key(body, path),
        result=_related_result(body, reads, path),
        where=where,
    )
    if where is not None and step.on != "item":
        raise InvalidExpressionError(
            "`where` is about the items, not their connections", path=path
        )
    return step


def _related_where(body: Mapping[str, object], path: str) -> Frozen | None:
    if "where" not in body:
        return None
    given = body["where"]
    if not isinstance(given, Mapping):
        raise InvalidExpressionError("`where` is a group of conditions", path=path)
    parts = [0]
    try:
        return _freeze(given, parts)
    except ValueError as exc:
        raise InvalidExpressionError(f"`where` {exc}", path=path) from exc


def _freeze(value: object, parts: list[int]) -> Frozen:
    parts[0] += 1
    if parts[0] > MAX_WHERE_PARTS:
        raise ValueError(f"has more than {MAX_WHERE_PARTS} parts")
    if isinstance(value, Mapping):
        if not all(isinstance(key, str) for key in value):
            raise ValueError("has a key that is not text")
        return FrozenObject(
            pairs=tuple((key, _freeze(value[key], parts)) for key in sorted(value))
        )
    if isinstance(value, list | tuple):
        return tuple(_freeze(item, parts) for item in value)
    if value is None or isinstance(value, str | int | float | bool):
        return value
    raise ValueError("holds something that is not JSON")


def where_json(step: Related) -> dict[str, object] | None:
    """Return the JSON of the step's `where`, or None if it has none."""
    return None if step.where is None else cast("dict[str, object]", _thaw(step.where))


def _thaw(value: Frozen) -> object:
    if isinstance(value, FrozenObject):
        return {key: _thaw(item) for key, item in value.pairs}
    if isinstance(value, tuple):
        return [_thaw(item) for item in value]
    return value


def _related_on(body: Mapping[str, object], path: str) -> On:
    on = body.get("on", "item")
    if on not in ONS:
        raise InvalidExpressionError("`on` is item or connection", path=path)
    return on


def _related_key(body: Mapping[str, object], path: str) -> str:
    key = body.get("key")
    if not isinstance(key, str) or not key or len(key) > MAX_KEY_LENGTH:
        raise InvalidExpressionError("`key` is the key of a field", path=path)
    return key


def _related_result(
    body: Mapping[str, object], reads: frozenset[ValueType], path: str
) -> ValueType:
    try:
        result = ValueType(str(body.get("result")))
    except ValueError:
        result = None
    if result is None or result not in reads:
        allowed = ", ".join(sorted(kind.value for kind in reads))
        raise InvalidExpressionError(f"`result` is {allowed} here", path=path)
    return result


def _parse_call(
    body: Mapping[str, object], path: str, depth: int, count: list[int]
) -> Call:
    _only(body, {"op", "fn", "args"}, path)
    name = body.get("fn")
    if not isinstance(name, str) or not name:
        raise InvalidExpressionError("`fn` is the name of a function", path=path)
    args = body.get("args", [])
    if not isinstance(args, Sequence) or isinstance(args, str):
        raise InvalidExpressionError("`args` is a list", path=path)
    return Call(
        function=name,
        args=tuple(
            _parse_node(arg, f"{path}.args[{index}]", depth + 1, count)
            for index, arg in enumerate(args)
        ),
    )


def _node_json(node: Node) -> dict[str, object]:
    if isinstance(node, Literal):
        return {"op": "literal", "type": node.type.value, "value": node.value}
    if isinstance(node, FieldRef):
        return {"op": "field", "key": node.key}
    if isinstance(node, Related):
        step: dict[str, object] = {
            "op": "related",
            "fn": node.function,
            "relationship": node.relationship,
            "direction": node.direction,
        }
        if node.result is not None:
            step |= {"on": node.on, "key": node.key, "result": node.result.value}
        if node.where is not None:
            step["where"] = where_json(node)
        return step
    return {
        "op": "call",
        "fn": node.function,
        "args": [_node_json(arg) for arg in node.args],
    }
