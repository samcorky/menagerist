"""How well a saved mapping fits a file's headers and its item type's fields."""

import uuid

from app.modules.transfer.application.mapping_fit import Fit, judge
from app.modules.transfer.domain.saved_mapping import MappingSettings, SavedMapping
from app.modules.transfer.domain.tabular import (
    ColumnMapping,
    ConnectionColumn,
    ConnectionEnd,
    ExtraField,
    ExtraFieldKind,
    FieldSpec,
)

FIELDS = (
    FieldSpec(
        key="catalogue",
        title="Catalogue",
        json_type="string",
        kind="text",
        options=None,
    ),
    FieldSpec(
        key="place", title="Place", json_type="object", kind="location", options=None
    ),
)
HEADERS = ("Title", "Cat. No.", "Paper", "Label", "Notes")
LABEL = ConnectionColumn(
    column="Label",
    relationship_type="released_by",
    item_type="label",
    row_end=ConnectionEnd.SOURCE,
)


def _mapping(
    *entries: ColumnMapping, key: str | None = None, **more: object
) -> SavedMapping:
    return SavedMapping.create(
        owner_id=uuid.UUID(int=0xA1),
        name="Discogs export",
        item_type="album",
        settings=MappingSettings(mapping=entries, key_field=key, **more),  # type: ignore[arg-type]
    )


TITLE = ColumnMapping(column="Title", target="name")
CATALOGUE = ColumnMapping(column="Cat. No.", target="catalogue")
PAPER = ColumnMapping(
    column="Paper",
    target=None,
    extra=ExtraField(key="paper", title="Paper", kind=ExtraFieldKind.TEXT),
)


def test_every_column_and_field_there_is_a_full_fit() -> None:
    """Columns it ignores, and other columns the file has, do not count."""
    mapping = _mapping(
        TITLE,
        CATALOGUE,
        PAPER,
        ColumnMapping(column="Gone", target=None),
        ColumnMapping(column="Notes", target="place.address"),
        key="catalogue",
        connections=(LABEL,),
    )
    fit = judge(mapping, HEADERS, FIELDS)
    assert fit is not None
    assert (
        fit.fit,
        fit.missing_columns,
        fit.gone_fields,
        fit.gone_details,
        fit.gone_connections,
        fit.key_missing,
    ) == (Fit.FULL, (), (), (), (), False)


def test_a_kept_column_can_be_the_key() -> None:
    """As the import allows."""
    fit = judge(_mapping(TITLE, PAPER, key="paper"), HEADERS, FIELDS)
    assert fit is not None
    assert fit.fit is Fit.FULL


def test_a_kept_column_the_file_lacks_cannot_be_the_key() -> None:
    """The file has no such column to read."""
    fit = judge(_mapping(TITLE, PAPER, key="paper"), ("Title",), FIELDS)
    assert fit is not None
    assert (fit.fit, fit.missing_columns, fit.key_missing) == (
        Fit.PARTIAL,
        ("Paper",),
        True,
    )


def test_none_of_its_columns_is_no_fit() -> None:
    """So it is not offered."""
    assert judge(_mapping(TITLE, CATALOGUE), ("Artist", "Year"), FIELDS) is None


def test_a_missing_column_is_a_partial_fit_that_names_it() -> None:
    """And a key read from it cannot be read."""
    fit = judge(_mapping(TITLE, CATALOGUE, key="catalogue"), ("Title",), FIELDS)
    assert fit is not None
    assert (fit.fit, fit.missing_columns, fit.key_missing) == (
        Fit.PARTIAL,
        ("Cat. No.",),
        True,
    )


def test_a_field_the_type_no_longer_has_is_gone() -> None:
    """The headers alone cannot tell two types apart, so the fields are checked."""
    fields = FIELDS[1:]
    fit = judge(_mapping(TITLE, CATALOGUE, key="catalogue"), HEADERS, fields)
    assert fit is not None
    assert (fit.fit, fit.gone_fields, fit.key_missing) == (
        Fit.PARTIAL,
        ("catalogue",),
        True,
    )


def test_a_kept_column_that_is_now_a_field_of_the_type_is_gone() -> None:
    """It would clash with the field, so it cannot be kept as it was."""
    fields = (
        *FIELDS,
        FieldSpec(
            key="paper", title="Paper", json_type="string", kind="text", options=None
        ),
    )
    fit = judge(_mapping(TITLE, PAPER), HEADERS, fields)
    assert fit is not None
    assert (fit.fit, fit.gone_details, fit.gone_fields) == (Fit.PARTIAL, ("Paper",), ())


def test_a_key_that_cannot_recognise_rows_is_missing() -> None:
    """A description never recognises a row."""
    described = ColumnMapping(column="Notes", target="description")
    fit = judge(_mapping(TITLE, described, key="description"), HEADERS, FIELDS)
    assert fit is not None
    assert (fit.fit, fit.key_missing) == (Fit.PARTIAL, True)


def test_a_connection_whose_type_is_gone_is_named() -> None:
    """By its connection type."""
    fit = judge(_mapping(TITLE, connections=(LABEL,)), HEADERS, FIELDS, ["Label"])
    assert fit is not None
    assert (fit.fit, fit.gone_connections, fit.gone_fields) == (
        Fit.PARTIAL,
        ("released_by",),
        (),
    )


def test_a_gone_connection_type_named_like_a_field_leaves_the_field() -> None:
    """Each kind is named apart, so the page clears only the connected column."""
    catalogue = ConnectionColumn(
        column="Label",
        relationship_type="catalogue",
        item_type="label",
        row_end=ConnectionEnd.SOURCE,
    )
    mapping = _mapping(TITLE, CATALOGUE, connections=(catalogue,))
    fit = judge(mapping, HEADERS, FIELDS, ["Label"])
    assert fit is not None
    assert (fit.gone_fields, fit.gone_connections) == ((), ("catalogue",))
