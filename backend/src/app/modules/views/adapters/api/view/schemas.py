import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from app.modules.views.application.create_view import CreateViewCommand
from app.modules.views.application.update_view import UpdateViewCommand
from app.modules.views.domain.view import MAX_NAME_LENGTH, View, ViewKind
from app.platform.request_model import RequestModel
from app.shared_kernel.slug_rules import MAX_SLUG_LENGTH

if TYPE_CHECKING:
    from app.modules.views.application.get_view import CheckedView

_FILTER_EXAMPLE: dict[str, Any] = {
    "v": 1,
    "where": {"op": "and", "children": [{"kind": "text", "q": "scott"}]},
}
_MAP_EXAMPLE: dict[str, Any] = {
    "kind": "map",
    "q": None,
    "type": "film",
    "filter": None,
    "field": {"key": "filmed_at", "sub_key": ""},
    "position": {"longitude": -0.1276, "latitude": 51.5072, "zoom": 9},
}
_CONNECTIONS_EXAMPLE: dict[str, Any] = {
    "kind": "connections",
    "q": None,
    "type": None,
    "filter": _FILTER_EXAMPLE,
    "start": "0192a1b2-3c4d-7e5f-8a9b-0c1d2e3f4a5b",
    "steps": 2,
    "connection": "directed-by",
    "as_list": False,
    "display": {
        "colour": True,
        "icons": False,
        "arrows": False,
        "names": "zoomed",
        "alone": True,
        "by_size": True,
        "size": 1,
        "spacing": 1,
    },
}
_TIMELINE_EXAMPLE: dict[str, Any] = {
    "kind": "timeline",
    "q": None,
    "type": "poster",
    "filter": None,
    "field": {"on": "connection", "key": "signed_on", "sub_key": ""},
    "within": "2020s",
    "oldest_first": True,
    "connections": [{"type": "at", "outgoing": True}],
    "lanes": {
        "by": "related",
        "relationship": "signed-by",
        "direction": "out",
        "layout": "columns",
        "order": "busiest",
        "shown": [],
        "most": 4,
        "rest": True,
        "none": True,
    },
}
_VIEW_EXAMPLE: dict[str, Any] = {
    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40",
    "name": "Ridley Scott films",
    "slug": "ridley-scott-films",
    "setup": _CONNECTIONS_EXAMPLE,
    "warnings": [],
    "created_at": "2026-12-26T10:14:44.465954Z",
    "updated_at": "2026-12-26T10:14:44.465954Z",
}


class ViewMapField(RequestModel):
    """The one location field a map shows."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MAP_EXAMPLE["field"]]})

    key: str = Field(description="The field's key.", max_length=200)
    sub_key: str = Field(
        default="", description="The key inside a group, if any.", max_length=200
    )


class ViewMapPosition(RequestModel):
    """Where a map is and how close."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_MAP_EXAMPLE["position"]]}
    )

    longitude: float = Field(description="Of the middle.", ge=-180, le=180)
    latitude: float = Field(description="Of the middle.", ge=-90, le=90)
    zoom: float = Field(description="0 is the whole world.", ge=0, le=24)


class ViewConnectionsDisplay(RequestModel):
    """How a connections map is drawn."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_CONNECTIONS_EXAMPLE["display"]]}
    )

    colour: bool = Field(default=True, description="Dots in their type's colour.")
    icons: bool = Field(default=False, description="The type's icon in its dot.")
    arrows: bool = Field(default=False, description="Which way connections read.")
    names: Literal["zoomed", "always", "picked"] = Field(
        description="When dots are named."
    )
    alone: bool = Field(
        default=True, description="Items joined to nothing else that is shown."
    )
    by_size: bool = Field(
        default=True, description="Dots bigger with more connections."
    )
    size: float = Field(default=1, description="How big dots are.", ge=0.5, le=2)
    spacing: float = Field(default=1, description="How far apart.", ge=0.5, le=2)


class _WhatIsShown(RequestModel):
    """What every view of Explore is narrowed by."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"q": "alien"}]})

    q: str | None = Field(
        default=None, description="The words searched for.", max_length=200
    )
    type: str | None = Field(
        default=None, description="The slug of the one item type shown.", max_length=200
    )
    filter: dict[str, Any] | None = Field(
        default=None,
        description="A search query, as for `POST /nodes/search`: `v` and `where`.",
    )


class MapViewSetup(_WhatIsShown):
    """A map as it was saved."""

    model_config = ConfigDict(json_schema_extra={"examples": [_MAP_EXAMPLE]})

    kind: Literal["map"] = Field(description="Which page of Explore it opens.")
    field: ViewMapField | None = Field(
        default=None, description="Show one location field; every one if null."
    )
    position: ViewMapPosition | None = Field(
        default=None, description="Where it was; null shows every place found."
    )


class ConnectionsViewSetup(_WhatIsShown):
    """A connections map as it was saved."""

    model_config = ConfigDict(json_schema_extra={"examples": [_CONNECTIONS_EXAMPLE]})

    kind: Literal["connections"] = Field(description="Which page of Explore it opens.")
    start: uuid.UUID | None = Field(
        default=None, description="The item it goes out from, if any."
    )
    steps: int = Field(
        default=1, description="How many connections away from `start`.", ge=1, le=3
    )
    connection: str | None = Field(
        default=None,
        description="The slug of the one connection type followed.",
        max_length=200,
    )
    as_list: bool = Field(default=False, description="Read as a list, not drawn.")
    display: ViewConnectionsDisplay = Field(
        default_factory=lambda: ViewConnectionsDisplay(names="zoomed"),
        description="How it is drawn.",
    )


class ViewTimelineField(RequestModel):
    """The one date field a timeline shows."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_TIMELINE_EXAMPLE["field"]]}
    )

    on: Literal["item", "connection"] = Field(
        description="Whether items or connections have it."
    )
    key: str = Field(description="The field's key.", max_length=200)
    sub_key: str = Field(
        default="", description="The key inside a group, if any.", max_length=200
    )


class ViewConnectionKind(RequestModel):
    """A kind of connection said under a timeline's events."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_TIMELINE_EXAMPLE["connections"][0]]}
    )

    type: str = Field(description="The slug of the connection type.", max_length=200)
    outgoing: bool = Field(
        default=True, description="Whether it goes from the item to another."
    )


class ViewTimelineLanes(RequestModel):
    """What splits a timeline into lanes, and how they are laid out."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [_TIMELINE_EXAMPLE["lanes"]]}
    )

    by: Literal["field", "related", "tag", "type"] = Field(
        description="As `POST /nodes/timeline` takes `lanes.by`."
    )
    type: str | None = Field(
        default=None, description="With `by` of field: the item type.", max_length=200
    )
    key: str | None = Field(
        default=None,
        description="With `by` of field: the field named by its key.",
        max_length=200,
    )
    relationship: str | None = Field(
        default=None,
        description="With `by` of related: the slug of the relationship.",
        max_length=200,
    )
    direction: Literal["out", "in", "any"] | None = Field(
        default=None, description="With `by` of related: which way it is read."
    )
    part: Literal["city", "country", "region"] | None = Field(
        default=None, description="With `by` of a location field: which part."
    )
    layout: Literal["columns", "bands", "one"] = Field(
        description="Side by side, along time a band each, or one lane at a time."
    )
    order: Literal["busiest", "name", "earliest", "own"] = Field(
        description="Of the lanes: most events first, by name, by their first date, "
        + "or as in `shown`.",
    )
    shown: list[Annotated[str, Field(max_length=10_000)]] = Field(
        description="The keys of the lanes chosen to be shown; the busiest if none.",
        max_length=100,
    )
    most: int = Field(
        default=4, description="The most lanes shown side by side.", ge=1, le=12
    )
    rest: bool = Field(
        default=True, description="Put the lanes not shown in one of their own."
    )
    none: bool = Field(
        default=True, description="Show the events in no lane in one of their own."
    )


class TimelineViewSetup(_WhatIsShown):
    """A timeline as it was saved."""

    model_config = ConfigDict(json_schema_extra={"examples": [_TIMELINE_EXAMPLE]})

    kind: Literal["timeline"] = Field(description="Which page of Explore it opens.")
    field: ViewTimelineField | None = Field(
        default=None, description="Show one date field; every one if null."
    )
    within: str | None = Field(
        default=None,
        description="The period in view: `1980s`, `1984` or `1984-03`; all if null.",
        pattern=r"^([0-9]{3}0s|[0-9]{4}(-(0[1-9]|1[0-2]))?)$",
    )
    oldest_first: bool = Field(default=False, description="Which way it reads.")
    connections: list[ViewConnectionKind] | None = Field(
        default=None,
        description="The kinds of connection said under each event, in order; "
        + "none if null.",
        max_length=100,
    )
    lanes: ViewTimelineLanes | None = Field(
        default=None, description="What splits it into lanes; none if null."
    )


type AnySetup = MapViewSetup | ConnectionsViewSetup | TimelineViewSetup
ViewSetup = Annotated[
    MapViewSetup | ConnectionsViewSetup | TimelineViewSetup,
    Field(discriminator="kind"),
]
_SETUP: TypeAdapter[AnySetup] = TypeAdapter(ViewSetup)


def _to_stored(setup: AnySetup) -> dict[str, Any]:
    """The setup as it is kept, without the kind, which has a column of its own."""
    return setup.model_dump(mode="json", exclude={"kind"})


def setup_to_store(raw: dict[str, Any]) -> dict[str, Any]:
    """Check a setup given whole, with its `kind`, and return it as it is kept.

    For setups that do not come through a request, such as an example pack's.

    Raises:
        pydantic.ValidationError: If it is not a setup a view can have.
    """
    return _to_stored(_SETUP.validate_python(raw))


def _from_stored(
    view: View,
) -> tuple[AnySetup, list[ViewWarningResponse]]:
    """Read a stored setup, falling back to an empty one that says so.

    A personal backup is a file anyone can edit, so what it brought may not make
    sense; one bad view must not fail the whole list.
    """
    kind = {"kind": view.kind.value}
    try:
        return _SETUP.validate_python({**view.setup, **kind}, extra="ignore"), []
    except ValidationError:
        return _SETUP.validate_python(kind), [
            ViewWarningResponse(
                path="", message="How this view was set up cannot be read."
            )
        ]


class CreateViewRequest(RequestModel):
    """Request body for saving a view."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"name": "Ridley Scott films", "setup": _CONNECTIONS_EXAMPLE},
                {"name": "Filmed near London", "setup": _MAP_EXAMPLE},
                {"name": "Signings", "setup": _TIMELINE_EXAMPLE},
            ]
        }
    )

    name: str = Field(description="The view's name.", max_length=MAX_NAME_LENGTH)
    slug: str | None = Field(
        default=None,
        max_length=MAX_SLUG_LENGTH,
        description="Derived from the name when omitted.",
    )
    setup: ViewSetup = Field(description="What it shows and how.")

    def to_command(self) -> CreateViewCommand:
        """Convert this request into a `CreateViewCommand`."""
        return CreateViewCommand(
            name=self.name,
            slug=self.slug,
            kind=ViewKind(self.setup.kind),
            setup=_to_stored(self.setup),
        )


class UpdateViewRequest(RequestModel):
    """Request body for changing a view. Omitted fields are left as they are."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"name": "Films by Ridley Scott", "regenerate_slug": True},
                {"slug": "ridley-scott"},
                {"setup": _CONNECTIONS_EXAMPLE},
            ]
        }
    )

    name: str | None = Field(
        default=None, description="The view's name.", max_length=MAX_NAME_LENGTH
    )
    slug: str | None = Field(
        default=None,
        max_length=MAX_SLUG_LENGTH,
        description=(
            "A new slug, normalised. Must be unused among your views and must not "
            + "look like an id. The old slug stops working."
        ),
    )
    regenerate_slug: bool = Field(
        default=False,
        description="Rebuild the slug from the name. Cannot be combined with `slug`.",
    )
    setup: ViewSetup | None = Field(
        default=None,
        description="Replaces the whole setup. Its `kind` must be the view's own.",
    )

    def to_command(self, view_id: uuid.UUID) -> UpdateViewCommand:
        """Convert this request into an `UpdateViewCommand`."""
        return UpdateViewCommand(
            view_id=view_id,
            name=self.name,
            slug=self.slug,
            regenerate_slug=self.regenerate_slug,
            kind=None if self.setup is None else ViewKind(self.setup.kind),
            setup=None if self.setup is None else _to_stored(self.setup),
        )


class ViewWarningResponse(BaseModel):
    """A part of a view that no longer applies."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "path": "where.children[1]",
                    "message": "The field 'rating' of 'film' no longer exists.",
                }
            ]
        }
    )

    path: str = Field(description="JSON path of the condition in the filter, if one.")
    message: str = Field(description="Why it no longer applies.")


class ViewResponse(BaseModel):
    """A saved view as returned by the API."""

    model_config = ConfigDict(json_schema_extra={"examples": [_VIEW_EXAMPLE]})

    id: uuid.UUID = Field(description="The view's id.")
    name: str = Field(description="Its name.")
    slug: str = Field(description="Its short name for links, unique among yours.")
    setup: ViewSetup = Field(description="What it shows and how.")
    warnings: list[ViewWarningResponse] = Field(
        description=(
            "Conditions of the filter that no longer apply; a list does not check "
            + "them. Whether the item, type or connection type it names is still there "
            + "is found out by opening it."
        )
    )
    created_at: datetime = Field(description="When it was saved.")
    updated_at: datetime = Field(description="When it last changed.")

    @classmethod
    def from_domain(cls, view: View) -> ViewResponse:
        """Build a response from a view whose filter was not checked."""
        setup, warnings = _from_stored(view)
        return cls(
            id=view.id,
            name=view.name,
            slug=str(view.slug),
            setup=setup,
            warnings=warnings,
            created_at=view.created_at,
            updated_at=view.updated_at,
        )

    @classmethod
    def from_checked(cls, checked: CheckedView) -> ViewResponse:
        """Build a response from a view with what its check found."""
        response = cls.from_domain(checked.view)
        response.warnings.extend(
            ViewWarningResponse(path=w.path, message=w.message)
            for w in checked.warnings
        )
        return response


class DeletedViewResponse(BaseModel):
    """A deleted view as listed in Recently deleted."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": "01978c3e-2b8b-7c3a-9c2e-3a2f6b9d4e40",
                    "name": "Ridley Scott films",
                    "kind": "connections",
                    "deleted_at": "2026-12-26T11:30:12.104233Z",
                }
            ]
        }
    )

    id: uuid.UUID = Field(description="The view's id.")
    name: str = Field(description="Its name.")
    kind: ViewKind = Field(description="Which page of Explore it opened.")
    deleted_at: datetime = Field(description="When it was deleted.")

    @classmethod
    def from_domain(cls, view: View) -> DeletedViewResponse:
        """Build a response from a deleted domain `View`."""
        # The repository only lists deleted rows, so the mark is always set.
        return cls(
            id=view.id,
            name=view.name,
            kind=view.kind,
            deleted_at=cast("datetime", view.deleted_at),
        )
