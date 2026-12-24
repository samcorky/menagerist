"""Read a settings field's group, environment name, annotations and validator.

Shared by every walker over the settings classes: the tunable-field discovery and the
generated reference.
"""

import re
from typing import TYPE_CHECKING, Annotated, Any, TypeAliasType, get_args, get_origin

from pydantic import AliasChoices, TypeAdapter

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic.fields import FieldInfo

    from app.platform.config._base import MenageristBaseSettings

# JSON Schema is an open-ended document; its members have no useful static type.
type JsonObject = dict[str, Any]


def group_name(group_type: type[MenageristBaseSettings]) -> str:
    """The declared group, else the class name: `ApiTokenSettings` is `api_token`."""
    if group_type.group is not None:
        return group_type.group
    name = group_type.__name__.removesuffix("Settings")
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def group_title(group_type: type[MenageristBaseSettings]) -> str:
    """The group's name for people, as declared with `label=`, else its name."""
    if group_type.label is not None:
        return group_type.label
    return group_name(group_type).replace("_", " ").capitalize()


def unwrap(field: FieldInfo) -> tuple[object, list[object]]:
    """Return the underlying type and every annotation, through `type` aliases."""
    markers = list(field.metadata)
    current: object = field.annotation
    while True:
        if isinstance(current, TypeAliasType):
            current = current.__value__
        elif get_origin(current) is Annotated:
            origin, *metadata = get_args(current)
            markers.extend(metadata)
            current = origin
        else:
            return current, markers


def env_name(group_type: type[MenageristBaseSettings], name: str) -> str:
    """The environment variable a field reads, honouring a string alias."""
    alias = group_type.model_fields[name].validation_alias
    if isinstance(alias, AliasChoices):
        alias = next((c for c in alias.choices if isinstance(c, str)), None)
    if isinstance(alias, str):
        return alias.upper()
    prefix = group_type.model_config.get("env_prefix", "")
    return f"{prefix}{name}".upper()


def env_aliases(group_type: type[MenageristBaseSettings], name: str) -> tuple[str, ...]:
    """The other environment variables a field also reads, after `env_name`."""
    alias = group_type.model_fields[name].validation_alias
    if not isinstance(alias, AliasChoices):
        return ()
    names = [c.upper() for c in alias.choices if isinstance(c, str)]
    return tuple(n for n in names[1:] if n != env_name(group_type, name))


def field_adapter[T](field: FieldInfo) -> TypeAdapter[T]:
    """Validate a value with the field's own constraints.

    The annotation alone drops constraints such as `ge=1`; they live in the field's
    metadata. `T` is the field's value type, which only the caller knows.
    """
    annotation: type[T] = field.annotation  # type: ignore[assignment]
    if field.metadata:
        annotation = Annotated[annotation, *field.metadata]  # type: ignore[assignment]
    return TypeAdapter(annotation)


def inline_schema(schema: JsonObject) -> JsonObject:
    """Replace a top-level `$ref` with its definition and drop `$defs`."""
    definitions = schema.get("$defs", {})
    while "$ref" in schema:
        target = definitions[schema["$ref"].rsplit("/", 1)[-1]]
        own = {k: v for k, v in schema.items() if k != "$ref"}
        # Both sides may carry hints: a type's own, and a field's added to them.
        hints = {**target.get("x-menagerist", {}), **own.get("x-menagerist", {})}
        schema = {**target, **own, **({"x-menagerist": hints} if hints else {})}
    return {k: v for k, v in schema.items() if k != "$defs"}


def _said(limit: str) -> str:
    """Write a limit as a person would: `1 days` reads as `1 day`."""
    return re.sub(r"^1 (day|min|h|s)s?$", r"1 \1", limit)


def time_limits(hints: JsonObject, quote: Callable[[str], str] = str) -> list[str]:
    """Return what a time setting is held to, as phrases such as `at least 1 h`.

    `hints` is the setting's `x-menagerist` data; `quote` styles each limit.
    """
    low, high = hints.get("ge"), hints.get("le")
    if low and _is_zero(low):
        low = None
    phrases = []
    if low and high:
        phrases.append(f"between {quote(_said(low))} and {quote(_said(high))}")
    elif low:
        phrases.append(f"at least {quote(_said(low))}")
    elif high:
        phrases.append(f"at most {quote(_said(high))}")
    if step := hints.get("multipleOf"):
        phrases.append(f"a multiple of {quote(_said(step))}")
    return phrases


def _is_zero(limit: str) -> bool:
    """A zero floor says nothing: a time cannot be negative."""
    return limit.split()[0] in {"0", "0.0"}
