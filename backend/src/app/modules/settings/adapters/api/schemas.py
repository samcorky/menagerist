"""Request and response bodies for the settings API."""

import uuid
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.settings.application.update_my_settings import UpdateMySettingsCommand
from app.modules.settings.application.update_settings import UpdateSettingsCommand
from app.modules.settings.domain.setting import ResolvedSetting  # noqa: TC001
from app.modules.settings.domain.settings_history import (
    SettingsAction,
    SettingsCause,
    SettingsHistoryEntry,
)
from app.platform.request_model import RequestModel

type SettingJson = Annotated[
    bool | int | float | str | list[str] | dict[str, Any] | list[dict[str, Any]],
    Field(
        description=(
            "A setting's value: a flag, number, text or list of text; a hidden "
            + "setting may also be an object or a list of objects."
        )
    ),
]


class SettingResponse(BaseModel):
    """One setting with its effective value and where that value came from."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "key": "enrichment_tmdb.lookups_per_second",
                    "group": "enrichment_tmdb",
                    "group_title": "TMDB",
                    "section_title": "Enrichment sources",
                    "title": "Lookups a second",
                    "description": "How many lookups are made to TMDB a second.",
                    "value": 4,
                    "source": "instance",
                    "locked": False,
                    "env_name": "MENAGERIST_ENRICHMENT_TMDB_LOOKUPS_PER_SECOND",
                    "restart_required": False,
                    "stored_invalid": False,
                    "hidden": False,
                }
            ]
        }
    )

    key: str = Field(description="Stable name of the setting, `group.field`.")
    group: str = Field(description="The part of the app the setting belongs to.")
    group_title: str = Field(
        description="The group's name for people, such as `Backups`; a heading."
    )
    section_title: str | None = Field(
        description=(
            "A heading that gathers several groups, such as `Enrichment sources`; "
            + "null when the group stands alone."
        )
    )
    title: str = Field(description="The setting's name, for people.")
    description: str | None = Field(
        description="What it does; null if the title says enough."
    )
    value: SettingJson = Field(description="The effective value.")
    source: Literal["default", "env_default", "instance", "user", "env"] = Field(
        description=(
            "Which layer supplied the value. `env_default` is a per-person "
            + "setting's default that the deployment sets through `env_name`."
        )
    )
    locked: bool = Field(
        description="True when the deployment sets the value, so it cannot be changed."
    )
    env_name: str | None = Field(
        description="The environment variable that sets this value, if any."
    )
    restart_required: bool = Field(
        description="True when a change only takes effect after a restart."
    )
    stored_invalid: bool = Field(
        description="True when a saved value no longer validates and is being ignored."
    )
    hidden: bool = Field(
        description=(
            "True for a per-person setting changed elsewhere in the app, so not "
            + "offered on a settings form."
        )
    )

    @classmethod
    def from_domain(cls, resolved: ResolvedSetting) -> SettingResponse:
        """Build the response for a resolved setting."""
        descriptor = resolved.descriptor
        return cls(
            key=descriptor.key,
            group=descriptor.group,
            group_title=descriptor.group_title or descriptor.group,
            section_title=descriptor.section_title or None,
            title=descriptor.title,
            description=descriptor.description,
            value=resolved.value,
            source=resolved.source.value,
            locked=resolved.locked,
            env_name=resolved.env_name,
            restart_required=descriptor.restart_required,
            stored_invalid=resolved.stored_invalid,
            hidden=descriptor.hidden,
        )


class UpdateSettingsRequest(RequestModel):
    """The settings to change, by key. Settings not named are left alone."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"values": {"backup.keep_last": 12, "backup.schedule": "0 4 * * *"}}
            ]
        }
    )

    values: dict[str, SettingJson] = Field(
        description="New value for each setting to change, keyed by setting key."
    )

    def to_command(self) -> UpdateSettingsCommand:
        """Convert to the use case's command."""
        return UpdateSettingsCommand(values=self.values)

    def to_own_command(self) -> UpdateMySettingsCommand:
        """Convert to the per-person use case's command."""
        return UpdateMySettingsCommand(values=self.values)


class SettingsHistoryEntryResponse(BaseModel):
    """One recorded change to settings."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e21",
                    "action": "updated",
                    "actor_id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e01",
                    "via_token": False,
                    "cause": "edit",
                    "changes": {
                        "enrichment_tmdb.lookups_per_second": {"old": 4, "new": 2}
                    },
                    "created_at": "2026-12-23T10:00:00Z",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The entry's id.")
    action: SettingsAction = Field(
        description="What happened: settings were saved, or a saved value was reset."
    )
    actor_id: uuid.UUID = Field(description="Who made the change.")
    via_token: bool = Field(description="Whether it was made with an access token.")
    cause: SettingsCause = Field(description="Why: a person's edit, or the system.")
    changes: dict[str, dict[str, Any]] = Field(
        description="Each setting changed, by key, with what it was (`old`) and "
        + "became (`new`); a missing `old` means it had no saved value and a "
        + "missing `new` that its saved value was removed."
    )
    created_at: datetime = Field(description="When it happened.")

    @classmethod
    def from_domain(cls, entry: SettingsHistoryEntry) -> SettingsHistoryEntryResponse:
        """Build from a recorded entry."""
        return cls(
            id=entry.id,
            action=entry.action,
            actor_id=entry.actor_id,
            via_token=entry.via_token,
            cause=entry.cause,
            changes=entry.changes,
            created_at=entry.at,
        )
