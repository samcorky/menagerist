"""`settings list`, `get`, `set` and `reset`: the Settings page, from the shell.

They run the same use cases as the page, as the system actor, so the same checks
apply and the history records each change as made by the server.
"""

import json
from collections import defaultdict
from typing import TYPE_CHECKING, Any

from rich.text import Text

from app.platform import cli_rich
from app.platform.cli_output import Report

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from rich.console import Console

    from app.modules.settings.domain.setting import ResolvedSetting
    from app.modules.settings.ports.unit_of_work import SettingsUnitOfWork

_SOURCES = {
    "default": "default",
    "env_default": "deployment default",
    "instance": "saved in the app",
    "env": "set by the deployment",
}

_SOURCE_COLOURS = {
    "default": "dim",
    "env_default": "cyan",
    "instance": "green",
    "env": "yellow",
}


def _shown(value: object) -> str:
    """A value as someone would type it: text as it is, anything else as JSON."""
    return value if isinstance(value, str) else json.dumps(value)


def parse_value(text: str) -> object:
    """What `set` was given: JSON when it parses (`true`, `30`, `["a"]`), else text."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def setting_row(setting: ResolvedSetting) -> dict[str, Any]:
    """A resolved setting as plain data: what JSON shows and the views read."""
    descriptor = setting.descriptor
    return {
        "key": descriptor.key,
        "title": descriptor.title,
        "section": descriptor.section_title or descriptor.group_title,
        "value": setting.value,
        "default": descriptor.default,
        "source": setting.source.value,
        "env_name": setting.env_name if setting.locked else None,
        "locked": setting.locked,
        "restart_required": descriptor.restart_required,
        "stored_invalid": setting.stored_invalid,
    }


def _source(row: Mapping[str, Any]) -> Text:
    source = str(row["source"])
    text = Text(_SOURCES.get(source, source), style=_SOURCE_COLOURS.get(source, ""))
    if row["env_name"]:
        text.append(f"\n{row['env_name']}", "dim")
    return text


def _notes(console: Console, row: Mapping[str, Any]) -> Text:
    notes = Text()
    if row["restart_required"]:
        notes.append("restart", "yellow")
    if row["stored_invalid"]:
        if notes:
            notes.append("  ")
        notes.append(f"{cli_rich.glyph(console, 'warn')} saved value ignored", "red")
    return notes


def render_settings(console: Console, rows: Sequence[Mapping[str, Any]]) -> None:
    """Settings grouped by section, each value with where it comes from."""
    if not rows:
        console.print(Text("No settings match.", style="dim italic"))
        return
    sections: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        sections[str(row["section"])].append(row)
    drawn = cli_rich.table("Setting", "Value", "From", "", title="Settings")
    for section, members in sections.items():
        drawn.add_row(Text(section, style="bold cyan"), Text(), Text(), Text())
        for position, row in enumerate(members):
            drawn.add_row(
                Text.assemble((f"  {row['title']}\n", ""), (f"  {row['key']}", "dim")),
                Text(_shown(row["value"]), style="bold"),
                _source(row),
                _notes(console, row),
                end_section=position == len(members) - 1,
            )
    console.print(drawn)


def render_setting(command: str, done: str | None = None) -> cli_rich.RichRenderer:
    """One setting in a panel, headed by what was done to it or by its name.

    Args:
        command: The command, shown as the panel's title (`get`, `set`, `reset`).
        done: What was done ("Setting changed"); the setting's name when nothing was.
    """

    def render(console: Console, row: Mapping[str, Any]) -> None:
        facts: dict[str, Any] = {
            "Key": Text(str(row["key"]), style="dim"),
            "Value": Text(_shown(row["value"]), style="bold"),
            "Default": Text(_shown(row["default"]), style="dim"),
            "From": _source(row),
        }
        notes = _notes(console, row)
        if notes:
            facts["Note"] = notes
        console.print(
            cli_rich.result_panel(
                console,
                done or f"{row['section']}: {row['title']}",
                severity="ok" if done else "info",
                body=cli_rich.facts(facts),
                title=f"settings {command}",
            )
        )

    return render


def _plain_rows(value: object) -> str:
    rows: Sequence[Mapping[str, Any]] = value  # type: ignore[assignment]
    return "\n".join(
        f"{row['key']}={_shown(row['value'])}  ({_SOURCES.get(row['source'])})"
        for row in rows
    )


def _uow() -> SettingsUnitOfWork:
    """The Settings page's unit of work, history included; tests swap it."""
    from app.entrypoints.api.shared.bridges.settings_history import (
        build_settings_history,
    )
    from app.modules.settings.adapters.persistence.unit_of_work import (
        create_settings_uow,
    )
    from app.platform.database import get_session_factory

    return create_settings_uow(get_session_factory(), build_settings_history)


async def _resolved() -> list[ResolvedSetting]:
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.entrypoints.api.shared.settings_reader import get_settings_catalogue
    from app.modules.settings.application.list_settings import (
        ListSettings,
        ListSettingsQuery,
    )
    from app.shared_kernel.actor import SYSTEM_ACTOR

    async with _uow() as repos:
        return await ListSettings(
            repos.values, get_access_guard(), get_settings_catalogue()
        ).handle(ListSettingsQuery(), SYSTEM_ACTOR)


def _one(key: str) -> dict[str, Any]:
    from app.modules.settings.domain.errors import UnknownSettingError
    from app.platform.database import run_async

    for setting in run_async(_resolved()):
        if setting.descriptor.key == key:
            return setting_row(setting)
    raise UnknownSettingError(key)


def list_settings(*, section: str | None = None) -> Report:
    """List the settings an administrator can change, and where each value is from.

    Args:
        section: Only the settings whose section title contains this text.
    """
    from app.platform.database import run_async

    rows = [setting_row(setting) for setting in run_async(_resolved())]
    if section is not None:
        rows = [row for row in rows if section.casefold() in row["section"].casefold()]
    return Report(
        value=rows,
        title="Settings",
        empty="No settings match.",
        rich=render_settings,
        plain=_plain_rows,
    )


def get_setting(key: str) -> Report:
    """Show one setting: its value, default and where the value is from.

    Args:
        key: The setting's key, as `settings list` shows it.
    """
    return Report(value=_one(key), rich=render_setting("get"))


async def _write(key: str, value: object | None) -> None:
    from app.entrypoints.api.shared.access_guard import get_access_guard
    from app.entrypoints.api.shared.settings_reader import get_settings_catalogue
    from app.modules.settings.application.reset_setting import (
        ResetSetting,
        ResetSettingCommand,
    )
    from app.modules.settings.application.update_settings import (
        UpdateSettings,
        UpdateSettingsCommand,
    )
    from app.shared_kernel.actor import SYSTEM_ACTOR

    guard, catalogue = get_access_guard(), get_settings_catalogue()
    if value is None:
        await ResetSetting(_uow(), guard, catalogue).handle(
            ResetSettingCommand(key=key), SYSTEM_ACTOR
        )
    else:
        await UpdateSettings(_uow(), guard, catalogue).handle(
            UpdateSettingsCommand(values={key: value}), SYSTEM_ACTOR
        )


def set_setting(key: str, value: str) -> Report:
    """Change a setting, checked as the Settings page checks it.

    Args:
        key: The setting's key, as `settings list` shows it.
        value: The new value: JSON where it parses (`true`, `30`, `["a", "b"]`),
            otherwise text.
    """
    from app.platform.database import run_async

    run_async(_write(key, parse_value(value)))
    return Report(value=_one(key), rich=render_setting("set", "Setting changed"))


def reset_setting(key: str) -> Report:
    """Forget a saved value, going back to the default or the deployment's value.

    Args:
        key: The setting's key, as `settings list` shows it.
    """
    from app.platform.database import run_async

    run_async(_write(key, None))
    return Report(value=_one(key), rich=render_setting("reset", "Setting reset"))
