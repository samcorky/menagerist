"""Describe every deployment setting and render the generated reference files.

Unlike `_discovery`, which keeps only the tunable and public fields for the settings
page, this walks every field of every settings class, so deployment-only variables
such as the media storage path are included. Secrets and credential URLs never have
their defaults written out.
"""

import re
import textwrap
from dataclasses import dataclass
from pathlib import PurePath
from types import UnionType
from typing import TYPE_CHECKING, Annotated, TypeAliasType, Union, get_args, get_origin

from pydantic import AnyUrl, SecretBytes, SecretStr, TypeAdapter
from pydantic.errors import PydanticInvalidForJsonSchema
from pydantic_core import MultiHostUrl

from app.platform.config._compose import (
    COMPOSE_GROUP,
    COMPOSE_SUMMARY,
    DESCRIPTIONS,
    check_descriptions,
    compose_defaults,
)
from app.platform.config._fields import (
    JsonObject,
    env_aliases,
    env_name,
    field_adapter,
    group_name,
    group_title,
    time_limits,
    unwrap,
)
from app.platform.config._markers import Internal, Scope, Tunable
from app.platform.config.dsn import mask_dsn
from app.platform.units import shipped_unit_lists

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Mapping

    from pydantic.fields import FieldInfo

    from app.platform.config._base import MenageristBaseSettings

ENV_EXAMPLE_PATH = ".env.example"
SETTINGS_DOC_PATH = "docs/settings.md"

_WIDTH = 88
_INTRO = (
    "Every deployment setting is an environment variable. Put the ones you change in a "
    + "`.env` file next to `compose.yaml`; "
    + f"[`{ENV_EXAMPLE_PATH}`](../{ENV_EXAMPLE_PATH}) lists them all with their "
    + "defaults. A list is comma-separated, and a sensitive value (a secret or a URL "
    + "with credentials) has no default here. Any setting can instead be read from a "
    + "file named after its variable in `/run/secrets` (Docker and Compose secrets "
    + "mount there); the environment variable wins when both are set. See "
    + "[Secrets from files](DEPLOYING.md#secrets-from-files)."
)
_IN_THE_APP = "\n".join(
    (
        "The **In the app** column says what setting a variable does:",
        "",
        "- **Deployment only**: it can only be set here.",
        "- **Admin setting**: administrators can change it on the Admin settings "
        + "page. Setting it here locks it there.",
        "- **Personal**: each person chooses their own on their Preferences page. "
        + "Setting it here changes only the default for people who haven't chosen.",
    )
)
_IN_THE_APP_SHORT = (
    "In the app says who else can change a variable: Deployment only (nobody), "
    + "Admin setting (administrators, unless it is set here) or Personal (each "
    + "person; set here, it is only the default)."
)
# Set by the Dockerfile, so a container differs from the defaults below. A test checks
# the Dockerfile still sets each of these.
IMAGE_VALUES = {
    "MENAGERIST_API_FRONTEND_DIST_PATH": "/app/frontend",
    "MENAGERIST_SERVER_IN_CONTAINER": "1",
}
_IMAGE_NOTE = (
    "The Docker image sets "
    + " and ".join(f"`{name}={value}`" for name, value in IMAGE_VALUES.items())
    + " itself, so in a container those two differ from the defaults listed here."
)
_SENSITIVE = (SecretStr, SecretBytes, AnyUrl, MultiHostUrl)
_UNSAFE_IN_DOTENV = re.compile(r"[^\w./:@,+-]")

# Named types in a JSON Schema reference, as (singular, plural) wording.
_NAMED_TYPES = {
    "Origin": ("origin", "origins"),
    "ProxyAddress": ("IP address or network", "IP addresses or networks"),
}
# JSON Schema formats of values that hold secrets or may embed credentials. Pydantic's
# `PostgresDsn` is not a `MultiHostUrl` subclass, so the Python types alone miss it.
_SENSITIVE_FORMATS = frozenset({"password", "multi-host-uri"})
_FORMAT_TYPES = {
    "path": "path",
    "zoneinfo": "time zone (IANA name)",
    "password": "secret",
    "multi-host-uri": "database URL",
}
# What a unit setting is called and an example of it, by unit list.
_UNIT_WORDS = {"data_size": ("size", "2 GiB"), "duration": ("time", "2 days")}
_JSON_TYPES = {"boolean": "true or false", "integer": "whole number", "string": "text"}


@dataclass(frozen=True, kw_only=True)
class SettingEntry:
    """One environment variable: how it is read, typed, defaulted and described."""

    env_name: str
    aliases: tuple[str, ...]
    group: str
    type_label: str
    allowed: str
    description: str
    default: str | None
    """The value to write; `None` when unset or withheld because it is sensitive."""
    shown_default: str | None
    """A safe rendering of a sensitive default (a masked URL), if one exists."""
    sensitive: bool
    tunable: bool
    restart_required: bool
    per_person: bool = False
    """Each person chooses the value; the variable only sets their default."""


@dataclass(frozen=True, kw_only=True)
class SettingsSection:
    """The settings of one group, which may span several classes."""

    group: str
    title: str
    summary: str
    entries: tuple[SettingEntry, ...]
    parent: str | None = None
    """The heading that gathers this group with others of its section, if it has one."""


def _leaves(tp: object) -> Iterator[object]:
    """Yield the concrete types inside aliases, `Annotated` and unions."""
    if isinstance(tp, TypeAliasType):
        yield from _leaves(tp.__value__)
    elif get_origin(tp) is Annotated:
        yield from _leaves(get_args(tp)[0])
    elif get_origin(tp) in (Union, UnionType):
        for member in get_args(tp):
            yield from _leaves(member)
    else:
        yield tp


def _sensitive_schema(schema: JsonObject) -> bool:
    members = [
        *schema.get("anyOf", []),
        *([schema["items"]] if "items" in schema else []),
    ]
    return schema.get("format") in _SENSITIVE_FORMATS or any(
        _sensitive_schema(member) for member in members
    )


def _is_sensitive(field: FieldInfo, schema: JsonObject) -> bool:
    """Whether the field holds a secret or a URL that may embed credentials."""
    base, _ = unwrap(field)
    return _sensitive_schema(schema) or any(
        isinstance(leaf, type) and issubclass(leaf, _SENSITIVE)
        for leaf in _leaves(base)
    )


def _code(text: str) -> str:
    """Inline code, widening the fence when the text itself holds a backtick."""
    return f"`` {text} ``" if "`" in text else f"`{text}`"


def _bounds(schema: JsonObject) -> str:
    low, above = schema.get("minimum"), schema.get("exclusiveMinimum")
    high = schema.get("maximum")
    if low is not None and high is not None:
        return f"{low} to {high}"
    if low is not None:
        return f"{low} or more"
    if above is not None:
        return f"more than {above}"
    if high is not None:
        return f"{high} or less"
    return ""


def _describe(
    schema: JsonObject, *, plural: bool = False
) -> tuple[list[str], list[str]]:
    """Return the type words and allowed-value phrases of a JSON Schema."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        singular, many = _NAMED_TYPES.get(name, (name.lower(), f"{name.lower()}s"))
        return [many if plural else singular], []
    if "anyOf" in schema:
        types: list[str] = []
        allowed: list[str] = []
        for member in schema["anyOf"]:
            if member.get("type") != "null":
                member_types, member_allowed = _describe(member, plural=plural)
                types += member_types
                allowed += member_allowed
        return list(dict.fromkeys(types)), allowed
    if "const" in schema:
        return [], [f"`{schema['const']}`"]
    if "enum" in schema:
        return ["text"], [f"`{value}`" for value in schema["enum"]]
    if schema.get("type") == "array":
        types, allowed = _describe(schema.get("items", {}), plural=True)
        label = f"comma-separated list of {' or '.join(types) or 'text'}"
        return [label], [f"{item} on its own" for item in allowed]
    return _describe_scalar(schema)


def _describe_scalar(schema: JsonObject) -> tuple[list[str], list[str]]:
    hints = schema.get("x-menagerist", {})
    allowed: list[str] = []
    if hints.get("kind") == "cron":
        return ["cron schedule"], ["five fields; empty turns the job off"]
    if hints.get("kind") == "units":
        keys = shipped_unit_lists()[hints["units"]].keys
        noun, example = _UNIT_WORDS[hints["units"]]
        label = f"{noun} ({', '.join(keys)})"
        return [label], [
            f"a number and a unit, such as `{example}`",
            *time_limits(hints, _code),
        ]
    label = _FORMAT_TYPES.get(
        schema.get("format", ""), _JSON_TYPES.get(schema.get("type", ""), "text")
    )
    if hints.get("unit") == "bytes":
        label = "size such as 100 MiB, or whole number of bytes"
    elif hints.get("unit"):
        label = f"{label} ({hints['unit']})"
    if bounds := _bounds(schema):
        allowed.append(bounds)
    if pattern := schema.get("pattern"):
        allowed.append(f"matching {_code(pattern)}")
    return [label], allowed


def _text(value: object) -> str:
    """Render a JSON-mode value the way an environment variable carries it."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ",".join(str(item) for item in value)
    return str(value)


def _with_type_hints(schema: JsonObject, defs: JsonObject | None = None) -> JsonObject:
    """Read a type's own `x-menagerist` hints together with the field's.

    A time setting's limits sit beside a `$ref` to its `Duration` type, whose hints
    say it is a time, or beside an `anyOf` when the setting may also be unset; the
    two sets of hints are one description of the setting.
    """
    defs = schema.get("$defs", {}) if defs is None else defs
    if "$ref" in schema:
        target = defs.get(schema["$ref"].rsplit("/", 1)[-1], {})
        if "x-menagerist" not in target:
            return schema
        own = {k: v for k, v in schema.items() if k not in {"$ref", "$defs"}}
        hints = {**target["x-menagerist"], **own.get("x-menagerist", {})}
        return {**target, **own, "x-menagerist": hints}
    if "anyOf" in schema:
        members = [_with_type_hints(member, defs) for member in schema["anyOf"]]
        kept = [member for member in members if member.get("type") != "null"]
        field_hints = schema.get("x-menagerist")
        if field_hints and len(kept) == 1:
            hints = {**kept[0].get("x-menagerist", {}), **field_hints}
            kept[0] = {**kept[0], "x-menagerist": hints}
            members = [kept[0] if m.get("type") != "null" else m for m in members]
            schema = {k: v for k, v in schema.items() if k != "x-menagerist"}
        return {**schema, "anyOf": members}
    return schema


def _entry(group_type: type[MenageristBaseSettings], name: str) -> SettingEntry:
    field = group_type.model_fields[name]
    adapter: TypeAdapter[object] = field_adapter(field)
    try:
        schema = adapter.json_schema(by_alias=False)
    except PydanticInvalidForJsonSchema:
        schema = {}
    types, allowed = _describe(_with_type_hints(schema))
    sensitive = _is_sensitive(field, schema)
    raw = field.get_default(call_default_factory=True)
    # A path dumps with the host's separators; the reference is the same on every OS.
    value = raw.as_posix() if isinstance(raw, PurePath) else None
    if value is None:
        value = adapter.dump_python(raw, mode="json")
    shown = mask_dsn(raw) if sensitive and "://" in str(raw) else None
    tunable = next((m for m in unwrap(field)[1] if isinstance(m, Tunable)), None)
    return SettingEntry(
        env_name=env_name(group_type, name),
        aliases=env_aliases(group_type, name),
        group=group_name(group_type),
        type_label=" or ".join(types) or "text",
        allowed=", ".join(allowed),
        description=field.description or "",
        default=None if sensitive or value is None else _text(value),
        shown_default=shown,
        sensitive=sensitive,
        tunable=tunable is not None,
        restart_required=tunable is not None and tunable.restart_required,
        per_person=tunable is not None and tunable.scope is Scope.USER,
    )


def _documented(field: FieldInfo) -> bool:
    """Whether a field has a variable to document.

    Internal fields have none, nor does a per-person setting with no env default.
    """
    markers = unwrap(field)[1]
    if any(isinstance(m, Internal) for m in markers):
        return False
    return all(m.env_default for m in markers if isinstance(m, Tunable))


def build_sections(
    groups: Iterable[type[MenageristBaseSettings]],
    compose_texts: Mapping[str, str] | None = None,
) -> list[SettingsSection]:
    """Describe every field of every class, merging classes that share a group.

    Fields marked `Internal` are left out. With `compose_texts` (the Compose files by
    name) the Compose variables follow as a last section.
    """
    entries: dict[str, list[SettingEntry]] = {}
    summaries: dict[str, str] = {}
    titles: dict[str, str] = {}
    parents: dict[str, str | None] = {}
    for group_type in groups:
        group = group_name(group_type)
        parents.setdefault(group, group_type.section)
        summary = (group_type.__doc__ or "").strip().splitlines()[0]
        summaries.setdefault(group, summary)
        titles.setdefault(group, group_title(group_type))
        entries.setdefault(group, []).extend(
            _entry(group_type, name)
            for name, field in group_type.model_fields.items()
            if _documented(field)
        )
    sections = [
        SettingsSection(
            group=group,
            title=titles[group],
            summary=summaries[group],
            entries=tuple(items),
            parent=parents[group],
        )
        for group, items in entries.items()
        if items
    ]
    sections = _gathered(sections)
    if compose_texts is not None:
        sections.append(_compose_section(compose_texts))
    return sections


def _gathered(sections: list[SettingsSection]) -> list[SettingsSection]:
    """Put the groups of one section together, where its first group stands."""
    parents = list(dict.fromkeys(s.parent for s in sections if s.parent is not None))
    placed: list[SettingsSection] = []
    for section in sections:
        if section.parent is None:
            placed.append(section)
        elif section.parent in parents:
            parents.remove(section.parent)
            placed.extend(s for s in sections if s.parent == section.parent)
    return placed


def _compose_section(texts: Mapping[str, str]) -> SettingsSection:
    """Describe the Compose variables found in the Compose files."""
    variables = compose_defaults(texts)
    check_descriptions(variables)
    return SettingsSection(
        group=COMPOSE_GROUP,
        title="Compose",
        summary=COMPOSE_SUMMARY,
        entries=tuple(
            SettingEntry(
                env_name=name,
                aliases=(),
                group=COMPOSE_GROUP,
                type_label="text",
                allowed="",
                description=DESCRIPTIONS[name],
                default=default,
                shown_default=None,
                sensitive=False,
                tunable=False,
                restart_required=False,
            )
            for name, default in variables.items()
        ),
    )


def _dotenv_value(value: str) -> str:
    return f'"{value}"' if _UNSAFE_IN_DOTENV.search(value) else value


def _comment(text: str) -> list[str]:
    return [f"# {line}" for line in textwrap.wrap(text, _WIDTH - 2)]


def _banner(title: str, rule: str) -> str:
    return f"# {rule * 4} {title} {rule * (_WIDTH - 8 - len(title))}"


def render_env_example(
    sections: Iterable[SettingsSection], *, enabled: bool = False
) -> str:
    """Render `.env.example`, every variable commented out with its default.

    Args:
        sections: The described settings.
        enabled: Uncomment each variable that has a default to write. Used to prove the
            defaults load; sensitive and unset variables stay commented.
    """
    lines = [
        "# Menagerist settings. Generated by `menagerist settings docs`; do not edit.",
        "# Copy to .env next to compose.yaml and uncomment only what you change.",
        f"# Every variable is described in {SETTINGS_DOC_PATH}.",
        *_comment(_IN_THE_APP_SHORT),
        *_comment(_IMAGE_NOTE.replace("`", "")),
    ]
    parent: str | None = None
    for section in sections:
        title = section.title
        if section.parent is not None and section.parent != parent:
            lines += ["", _banner(section.parent, "=")]
        parent = section.parent
        lines += ["", _banner(title, "-" if section.parent is not None else "=")]
        lines += _comment(section.summary)
        for entry in section.entries:
            lines.append("")
            lines += _comment(entry.description)
            if entry.allowed:
                lines += _comment(f"Allowed: {entry.allowed}.")
            lines += _comment(f"In the app: {_in_the_app(entry)}.")
            if entry.aliases:
                lines += _comment(f"Also read from {', '.join(entry.aliases)}.")
            if entry.sensitive:
                lines += _comment("Sensitive: no default is written here.")
                lines += _comment("Best given as a secrets file.")
            if entry.default is None:
                lines.append(f"# {entry.env_name}=")
                continue
            prefix = "" if enabled else "# "
            lines.append(f"{prefix}{entry.env_name}={_dotenv_value(entry.default)}")
    return "\n".join(lines) + "\n"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _default_cell(entry: SettingEntry) -> str:
    if entry.sensitive:
        return f"`{entry.shown_default}`" if entry.shown_default else "none (sensitive)"
    if entry.default is None:
        return "unset"
    return f"`{entry.default}`" if entry.default else "empty"


def _notes(entry: SettingEntry) -> str:
    notes = [entry.description]
    if entry.sensitive:
        notes.append("Sensitive: best given as a secrets file.")
    if entry.aliases:
        notes.append(f"Also read from `{'`, `'.join(entry.aliases)}`.")
    if entry.restart_required:
        notes.append("Needs a restart.")
    return " ".join(notes)


def _in_the_app(entry: SettingEntry) -> str:
    """Who can change the setting in the app, and what setting the variable does."""
    if entry.per_person:
        return "Personal"
    if entry.tunable:
        return "Admin setting"
    return "Deployment only"


def render_settings_doc(sections: Iterable[SettingsSection]) -> str:
    """Render the settings reference: one table per group."""
    lines = [
        "# Settings reference",
        "",
        "<!-- Generated by `menagerist settings docs`; do not edit. -->",
        "",
        _INTRO,
        "",
        _IN_THE_APP,
        "",
        _IMAGE_NOTE,
    ]
    parent: str | None = None
    for section in sections:
        if section.parent is not None and section.parent != parent:
            lines += ["", f"## {section.parent}"]
        parent = section.parent
        heading = "###" if section.parent is not None else "##"
        lines += ["", f"{heading} {section.title}", "", section.summary, ""]
        lines += [
            "| Variable | Type | Default | Allowed values | In the app | Notes |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
        lines += [
            "| "
            + " | ".join(
                (
                    f"`{entry.env_name}`",
                    _cell(entry.type_label),
                    _cell(_default_cell(entry)),
                    _cell(entry.allowed or "any"),
                    _in_the_app(entry),
                    _cell(_notes(entry)),
                )
            )
            + " |"
            for entry in section.entries
        ]
    return "\n".join(lines) + "\n"


def reference_files(
    groups: Iterable[type[MenageristBaseSettings]],
    compose_texts: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The generated files, as repository-relative paths and their contents."""
    sections = build_sections(groups, compose_texts)
    return {
        ENV_EXAMPLE_PATH: render_env_example(sections),
        SETTINGS_DOC_PATH: render_settings_doc(sections),
    }
