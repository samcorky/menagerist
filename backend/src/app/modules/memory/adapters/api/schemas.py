"""Request and response bodies for the memory API."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from app.modules.memory.application.sync_memory_list import (
    OfferedEntry,
    SyncMemoryListCommand,
)
from app.modules.memory.domain.memory import MAX_OFFERED, MemoryEntry
from app.platform.request_model import RequestModel


class MemoryEntryResponse(BaseModel):
    """One remembered thing, or the mark that it was forgotten."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "key": "dune",
                    "value": {"text": "Dune"},
                    "at": "2026-12-20T10:15:00Z",
                    "removed": False,
                }
            ]
        }
    )

    key: str = Field(description="What names the entry within its list.")
    value: dict[str, str] = Field(
        description="The entry's fields; empty for a forgotten entry."
    )
    at: datetime = Field(
        description="The server's time when it was last remembered or forgotten."
    )
    removed: bool = Field(
        description="True when the entry was forgotten; devices drop it on sight."
    )

    @classmethod
    def from_domain(cls, entry: MemoryEntry) -> MemoryEntryResponse:
        """Build the response for an entry."""
        return cls(key=entry.key, value=entry.value, at=entry.at, removed=entry.removed)


class MemoryResponse(BaseModel):
    """Every list that has entries, newest first."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "lists": {
                        "palette.searches": [
                            {
                                "key": "dune",
                                "value": {"text": "Dune"},
                                "at": "2026-12-20T10:15:00Z",
                                "removed": False,
                            }
                        ]
                    }
                }
            ]
        }
    )

    lists: dict[str, list[MemoryEntryResponse]] = Field(
        description="Each list's entries by list key, newest first."
    )


class OfferedEntryRequest(RequestModel):
    """What happened on a device to one key."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [{"key": "dune", "value": {"text": "Dune"}, "removed": False}]
        },
    )

    key: Annotated[str, Field(description="What names the entry within its list.")]
    value: Annotated[
        dict[str, str],
        Field(description="The entry's fields; leave empty when `removed` is true."),
    ] = {}  # noqa: RUF012 - a pydantic default, copied per instance
    removed: Annotated[
        bool, Field(description="True to forget the entry on every device.")
    ] = False


class SyncMemoryListRequest(RequestModel):
    """What happened on a device to one list."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"entries": [{"key": "dune", "value": {"text": "Dune"}}]}]
        }
    )

    entries: list[OfferedEntryRequest] = Field(
        max_length=MAX_OFFERED,
        description=(
            "What changed on this device since its last sync, oldest first; send "
            + "none to only read the list. The server stamps the time, so a device's "
            + "clock never matters."
        ),
    )

    def to_command(self, list_key: str) -> SyncMemoryListCommand:
        """Convert to the use case's command."""
        return SyncMemoryListCommand(
            list_key=list_key,
            entries=[
                OfferedEntry(key=e.key, value=e.value, removed=e.removed)
                for e in self.entries
            ],
        )
