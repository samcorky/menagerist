"""What the enrichment queue's routes take and answer."""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.enrichment.domain.enrichment_run import (
    MAX_RUN_ITEMS,
    EnrichmentRun,
    EnrichmentRunStatus,
    ItemResult,
    RunKind,
)
from app.platform.request_model import RequestModel

_ID = "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e20"
_AT = "2026-12-04T19:00:00Z"
_LINK_EXAMPLE: dict[str, Any] = {
    "provider": "wikidata",
    "external_id": "Q190192",
    "title": "Dune",
    "made_at": "2026-12-05T12:00:03Z",
    "because": "",
}
_FAILURE_EXAMPLE: dict[str, Any] = {
    "provider": "open_library",
    "reason": "Open Library could not be reached just now. Try again later.",
}
_RESULT_EXAMPLE: dict[str, Any] = {
    "item_id": _ID,
    "linked": [_LINK_EXAMPLE],
    "choose": [],
    "failed": [],
    "fill": [],
    "written": [],
    "found": 0,
    "differs": [],
    "unlinked": False,
    "needs_review": False,
}
_SUMMARY_EXAMPLE: dict[str, Any] = {
    "id": _ID,
    "kind": "link",
    "status": "running",
    "total": 120,
    "done": 84,
    "linked": 61,
    "to_review": 14,
    "to_fill": 0,
    "filled": 0,
    "fields_written": 0,
    "found_nothing": 9,
    "found": 0,
    "unlinked": 0,
    "failed": 2,
    "created_at": _AT,
    "started_at": _AT,
    "finished_at": None,
    "undone_at": None,
    "failure": None,
    "scheduled": False,
}
RUN_SUMMARY_EXAMPLE = _SUMMARY_EXAMPLE
RUN_EXAMPLE = {**_SUMMARY_EXAMPLE, "results": [_RESULT_EXAMPLE]}


class StartRunRequest(RequestModel):
    """Work to queue over some items."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"kind": "link", "item_ids": [_ID]}]}
    )

    kind: RunKind = Field(description="What to do with each item.")
    item_ids: list[uuid.UUID] = Field(
        min_length=1,
        max_length=MAX_RUN_ITEMS,
        description="The items, worked in this order; a repeat counts once.",
    )


class ApplyRunFillsRequest(RequestModel):
    """Which items of a fill run to write the found fields into."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"item_ids": [_ID]}, {"item_ids": None}]}
    )

    item_ids: list[uuid.UUID] | None = Field(
        default=None,
        max_length=MAX_RUN_ITEMS,
        description="The items to write. Leave out, or send null, for every item "
        + "still waiting.",
    )


class RunLinkResponse(BaseModel):
    """A link a run made."""

    model_config = ConfigDict(json_schema_extra={"examples": [_LINK_EXAMPLE]})

    provider: str = Field(description="Key of the source.")
    external_id: str = Field(description="The source's id for the record.")
    title: str = Field(description="The record's title.")
    made_at: datetime | None = Field(
        default=None,
        description="When it was made; null for a run from before links were timed.",
    )
    because: str = Field(
        default="",
        description="Why, when sources agreeing on the item made it, in words for a "
        + 'person ("TMDB and Wikidata agree: IMDb nm0001687"); empty otherwise.',
    )


class RunFailureResponse(BaseModel):
    """Why something could not be done for an item."""

    model_config = ConfigDict(json_schema_extra={"examples": [_FAILURE_EXAMPLE]})

    provider: str = Field(
        description="Key of the source, or empty when it was the item itself."
    )
    reason: str = Field(description="What went wrong, in words for a person.")


class RunFillResponse(BaseModel):
    """A field a fill run would write into an item."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"key": "birthplace", "title": "Birthplace", "value": "Leeds"}]
        }
    )

    key: str = Field(description="The field's key.")
    title: str = Field(description="What the item's type calls the field.")
    value: Any = Field(
        description="What would be written, in the field's own shape: text, a "
        + "number, a date, a list or an object such as a place."
    )


class RunItemResponse(BaseModel):
    """What became of one item."""

    model_config = ConfigDict(json_schema_extra={"examples": [_RESULT_EXAMPLE]})

    item_id: uuid.UUID = Field(description="The item.")
    linked: list[RunLinkResponse] = Field(description="Links made.")
    choose: list[str] = Field(
        description="Sources holding several candidates, for the person to pick."
    )
    failed: list[RunFailureResponse] = Field(description="What could not be done.")
    fill: list[RunFillResponse] = Field(
        description="Fields of the item a fill run found something to write into, "
        + "still to be written, with what it would write."
    )
    written: list[str] = Field(
        description="Fields written into the item from this run: by an apply, or "
        + "at once by an enrich run."
    )
    found: int = Field(description="Gaps a scan recorded around the item.")
    differs: list[str] = Field(
        description="Fields an enrich run left alone because a source holds "
        + "another value than the item, for the person to review."
    )
    unlinked: bool = Field(
        description="Whether an enrich run left the item alone for having no link."
    )
    needs_review: bool = Field(
        description="Whether the person has something left to do about it."
    )

    @classmethod
    def from_domain(cls, result: ItemResult) -> RunItemResponse:
        """Word one result."""
        return cls(
            item_id=result.item_id,
            linked=[
                RunLinkResponse(
                    provider=made.provider,
                    external_id=made.external_id,
                    title=made.title,
                    made_at=made.made_at,
                    because=made.because,
                )
                for made in result.linked
            ],
            choose=list(result.choose),
            failed=[
                RunFailureResponse(provider=provider, reason=reason)
                for provider, reason in result.failed
            ],
            fill=[
                RunFillResponse(key=f.key, title=f.title, value=f.value)
                for f in result.fill
            ],
            written=list(result.written),
            found=result.found,
            differs=list(result.differs),
            unlinked=result.unlinked,
            needs_review=result.needs_review,
        )


class RunSummaryResponse(BaseModel):
    """A run and how far it has got."""

    model_config = ConfigDict(json_schema_extra={"examples": [_SUMMARY_EXAMPLE]})

    id: uuid.UUID = Field(description="The run's id.")
    kind: RunKind = Field(description="What it does with each item.")
    status: EnrichmentRunStatus = Field(description="Where it has got to.")
    total: int = Field(description="Items it covers.")
    done: int = Field(description="Items worked so far.")
    linked: int = Field(description="Links made.")
    to_review: int = Field(description="Items waiting for the person.")
    to_fill: int = Field(
        description="Items a fill run found fields for that are not yet written."
    )
    filled: int = Field(
        description="Items fields were written into: by an apply, or by an enrich run."
    )
    fields_written: int = Field(
        default=0, description="Fields written, across all the run's items."
    )
    found_nothing: int = Field(description="Items nothing was found for.")
    found: int = Field(description="Gaps a scan recorded.")
    unlinked: int = Field(
        description="Items an enrich run left alone for having no link yet."
    )
    failed: int = Field(
        description="Items a source could not be read for; they are among those "
        + "waiting for the person to try again."
    )
    created_at: datetime = Field(description="When it was queued.")
    started_at: datetime | None = Field(
        default=None, description="When the worker first took it."
    )
    finished_at: datetime | None = Field(default=None, description="When it ended.")
    undone_at: datetime | None = Field(
        default=None, description="When its links were taken back."
    )
    failure: str | None = Field(
        default=None, description="Why it could not go on, if it failed."
    )
    scheduled: bool = Field(
        default=False,
        description="Whether the scheduled source check queued it, not the person.",
    )

    @classmethod
    def from_domain(cls, run: EnrichmentRun) -> RunSummaryResponse:
        """Sum a run up."""
        return cls(**_summary(run))


class RunResponse(RunSummaryResponse):
    """A run with what became of each item worked."""

    model_config = ConfigDict(json_schema_extra={"examples": [RUN_EXAMPLE]})

    results: list[RunItemResponse] = Field(description="One for each item worked.")

    @classmethod
    def from_domain(cls, run: EnrichmentRun) -> RunResponse:
        """Word the whole run."""
        results = [RunItemResponse.from_domain(result) for result in run.results]
        return cls(**_summary(run), results=results)


class RunFillFailureResponse(BaseModel):
    """An item an apply could not write to."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"item_id": _ID, "reason": "This item has changed since you read it."}
            ]
        }
    )

    item_id: uuid.UUID = Field(description="The item.")
    reason: str = Field(description="Why, in words for a person.")


class ApplyRunFillsResponse(BaseModel):
    """What applying a fill run's found fields did."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"run": RUN_EXAMPLE, "filled": 12, "failed": []}]
        }
    )

    run: RunResponse = Field(description="The run as it is now.")
    filled: int = Field(description="Items fields were written into.")
    failed: list[RunFillFailureResponse] = Field(
        description="Items nothing was written to. They stay waiting."
    )


class UndoRunResponse(BaseModel):
    """What undoing a run took back."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"removed": 61, "restored": 0}]}
    )

    removed: int = Field(
        description="Links removed. Ones changed or filled from since are kept."
    )
    restored: int = Field(
        default=0,
        description="Items an enrich run wrote into that were put back. "
        + "Values changed since are kept.",
    )


def _summary(run: EnrichmentRun) -> dict[str, object]:
    return {
        "id": run.id,
        "kind": run.kind,
        "status": run.status,
        "total": run.total,
        "done": run.done,
        "linked": run.linked,
        "to_review": run.to_review,
        "to_fill": run.to_fill,
        "filled": run.filled,
        "fields_written": run.fields_written,
        "found_nothing": run.found_nothing,
        "found": run.found,
        "unlinked": run.unlinked,
        "failed": run.failed,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "undone_at": run.undone_at,
        "failure": run.failure,
        "scheduled": run.scheduled,
    }
