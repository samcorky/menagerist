"""`settings list`, `get`, `set` and `reset`, over the in-memory settings store."""

import io
import json
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any

import pytest
from pydantic import Field, TypeAdapter
from rich.console import Console

from app.entrypoints.api.shared import settings_reader
from app.entrypoints.cli import settings as settings_cli
from app.modules.settings.adapters.persistence.in_memory_setting_value_repository import (  # noqa: E501
    InMemorySettingValueRepository,
)
from app.modules.settings.adapters.persistence.in_memory_settings_history import (
    InMemorySettingsHistory,
)
from app.modules.settings.adapters.persistence.unit_of_work import (
    create_in_memory_settings_uow,
)
from app.modules.settings.adapters.platform.pydantic_settings_catalogue import (
    PydanticSettingsCatalogue,
)
from app.modules.settings.domain.errors import SettingLockedError, UnknownSettingError
from app.modules.settings.domain.setting import (
    Pin,
    SettingDescriptor,
    SettingScope,
    SettingValue,
)
from app.platform.cli_output import OutputFormat, emit_result, set_format
from app.shared_kernel.errors import DomainError

type Renderer = Callable[[Console, Any], None]


def _descriptor(
    key: str, default: SettingValue, *, restart: bool = False
) -> SettingDescriptor:
    return SettingDescriptor(
        key=key,
        group=key.split(".")[0],
        title=key.split(".")[1].replace("_", " ").capitalize(),
        description=None,
        scope=SettingScope.INSTANCE,
        restart_required=restart,
        default=default,
        env_name="MENAGERIST_" + key.replace(".", "_").upper(),
        section_title=key.split(".")[0].capitalize(),
    )


@pytest.fixture
def history() -> InMemorySettingsHistory:
    """What the changes recorded."""
    return InMemorySettingsHistory()


@pytest.fixture(autouse=True)
def store(
    monkeypatch: pytest.MonkeyPatch, history: InMemorySettingsHistory
) -> InMemorySettingValueRepository:
    """Two backup settings, one fixed by the deployment, over an empty store."""
    repo = InMemorySettingValueRepository()
    catalogue = PydanticSettingsCatalogue(
        [
            _descriptor("backup.keep_last", 7),
            _descriptor("backup.schedule", "0 3 * * *", restart=True),
            _descriptor("api.page_size", 50),
        ],
        {
            "backup.keep_last": TypeAdapter(Annotated[int, Field(ge=1)]),
            "backup.schedule": TypeAdapter(str),
            "api.page_size": TypeAdapter(Annotated[int, Field(ge=1)]),
        },
        {"api.page_size": Pin(env_name="MENAGERIST_API_PAGE_SIZE", value=100)},
    )
    # Cached, as the real one is: the shared fixtures clear it after each test.
    monkeypatch.setattr(
        settings_reader,
        "get_settings_catalogue",
        lru_cache(maxsize=1)(lambda: catalogue),
    )
    monkeypatch.setattr(
        settings_cli,
        "_uow",
        lambda: create_in_memory_settings_uow(repo, history),
    )
    return repo


def _rows() -> list[dict[str, Any]]:
    value = settings_cli.list_settings().value
    assert isinstance(value, list)
    return value


def test_list_shows_each_value_and_where_it_is_from() -> None:
    """Defaults, and a value the deployment sets with its variable."""
    rows = {row["key"]: row for row in _rows()}
    assert rows["backup.keep_last"] | {"default": 7} == {
        "key": "backup.keep_last",
        "title": "Keep last",
        "section": "Backup",
        "value": 7,
        "default": 7,
        "source": "default",
        "env_name": None,
        "locked": False,
        "restart_required": False,
        "stored_invalid": False,
    }
    assert rows["api.page_size"]["value"] == 100
    assert rows["api.page_size"]["source"] == "env"
    assert rows["api.page_size"]["env_name"] == "MENAGERIST_API_PAGE_SIZE"


def test_list_narrows_to_a_section() -> None:
    """Matched on the section title, any case."""
    value = settings_cli.list_settings(section="back").value
    assert isinstance(value, list)
    assert {row["key"] for row in value} == {"backup.keep_last", "backup.schedule"}


def test_set_saves_a_checked_value_and_records_it(
    history: InMemorySettingsHistory,
) -> None:
    """JSON where it parses; the change is in the history, made by the server."""
    report = settings_cli.set_setting("backup.keep_last", "14")
    assert report.value["value"] == 14  # type: ignore[index]
    assert report.value["source"] == "instance"  # type: ignore[index]
    assert settings_cli.get_setting("backup.keep_last").value["value"] == 14  # type: ignore[index]
    assert len(history.recorded) == 1

    settings_cli.set_setting("backup.schedule", "0 4 * * *")
    assert settings_cli.get_setting("backup.schedule").value["value"] == "0 4 * * *"  # type: ignore[index]


def test_set_refuses_what_the_page_refuses() -> None:
    """A value the schema refuses, a setting the deployment fixes, an unknown key."""
    with pytest.raises(DomainError):
        settings_cli.set_setting("backup.keep_last", "0")
    with pytest.raises(SettingLockedError, match="MENAGERIST_API_PAGE_SIZE"):
        settings_cli.set_setting("api.page_size", "10")
    with pytest.raises(UnknownSettingError):
        settings_cli.set_setting("nope.nothing", "1")
    with pytest.raises(UnknownSettingError):
        settings_cli.get_setting("nope.nothing")


def test_reset_goes_back_to_the_default() -> None:
    """A saved value is forgotten."""
    settings_cli.set_setting("backup.keep_last", "14")
    report = settings_cli.reset_setting("backup.keep_last")
    assert report.value["value"] == 7  # type: ignore[index]
    assert report.value["source"] == "default"  # type: ignore[index]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("true", True),
        ("30", 30),
        ('["a", "b"]', ["a", "b"]),
        ("0 3 * * *", "0 3 * * *"),
    ],
)
def test_values_are_json_where_they_parse(text: str, value: object) -> None:
    """Else they are text."""
    assert settings_cli.parse_value(text) == value


def test_plain_and_json_output(capsys: pytest.CaptureFixture[str]) -> None:
    """One `key=value` line per setting piped; the rows as JSON."""
    set_format(OutputFormat.PLAIN)
    emit_result(settings_cli.list_settings())
    lines = capsys.readouterr().out.splitlines()
    assert "backup.keep_last=7  (default)" in lines
    assert "api.page_size=100  (set by the deployment)" in lines
    set_format(OutputFormat.JSON)
    emit_result(settings_cli.list_settings())
    assert len(json.loads(capsys.readouterr().out)) == 3


def _draw(renderer: Renderer, value: object, *, ascii_only: bool = False) -> str:
    if ascii_only:
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="ascii", errors="strict")
        renderer(Console(file=stream, width=110, color_system=None), value)
        stream.flush()
        return raw.getvalue().decode("ascii")
    out = io.StringIO()
    renderer(Console(file=out, width=110, highlight=False), value)
    return out.getvalue()


def test_the_views_show_sections_sources_and_notes() -> None:
    """Grouped by section; the deployment's variable; a restart noted."""
    out = _draw(settings_cli.render_settings, _rows())
    assert "Backup" in out
    assert "set by the deployment" in out
    assert "MENAGERIST_API_PAGE_SIZE" in out
    assert "restart" in out
    assert "No settings match." in _draw(settings_cli.render_settings, [])
    assert "Backup" in _draw(settings_cli.render_settings, _rows(), ascii_only=True)
    one = settings_cli.get_setting("backup.schedule")
    assert one.rich is not None
    shown = _draw(one.rich, one.value)
    assert "0 3 * * *" in shown
    assert "restart" in shown


def test_a_saved_value_that_no_longer_fits_is_flagged() -> None:
    """The page ignores it, and so does the shell, saying so."""
    row = {**_rows()[0], "stored_invalid": True}
    assert "saved value ignored" in _draw(settings_cli.render_settings, [row])
    assert "saved value ignored" in _draw(
        settings_cli.render_settings, [row], ascii_only=True
    )
