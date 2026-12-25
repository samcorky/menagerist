"""An archive's manifest is read strictly, as anyone can write one."""

from typing import Any

import pytest

from app.modules.transfer.domain import bundle_archive
from app.modules.transfer.domain.bundle_archive import (
    check_attachments,
    manifest_from_data,
    short_name,
)
from app.modules.transfer.domain.errors import InvalidBundleError

SHA = "a" * 64
FILE: dict[str, Any] = {"sha256": SHA, "size": 5, "content_type": "image/png"}
ON_ITEM: dict[str, Any] = {"sha256": SHA, "filename": "a.png", "item": "disc"}


def _data(**changes: object) -> dict[str, Any]:
    return {
        "format": "menagerist-bundle-files",
        "version": 1,
        "files": [FILE],
        "attachments": [ON_ITEM],
        **changes,
    }


def test_a_manifest_reads_back_in_order() -> None:
    """With each file's size counted once."""
    manifest = manifest_from_data(
        _data(attachments=[ON_ITEM, {**ON_ITEM, "item": None, "connection": 0}])
    )
    assert (manifest.total_size, manifest.attached_size) == (5, 10)
    assert [(a.item_ref, a.connection) for a in manifest.attachments] == [
        ("disc", None),
        (None, 0),
    ]


@pytest.mark.parametrize(
    ("data", "message"),
    [
        ([], "must be an object"),
        (_data(format="other"), "not one Menagerist exported"),
        (_data(version=2), "cannot read"),
        (_data(files=None), "needs files"),
        (_data(files=["x"]), "must be an object"),
        (_data(files=[{**FILE, "sha256": "../x"}]), "not SHA-256"),
        (_data(files=[{**FILE, "size": -1}]), "whole number"),
        (_data(files=[{**FILE, "size": True}]), "whole number"),
        (_data(files=[{**FILE, "content_type": ""}]), "content_type"),
        (_data(files=[FILE, FILE]), "same file twice"),
        (_data(attachments=[{**ON_ITEM, "filename": "x" * 256}]), "filename"),
        (_data(attachments=[{**ON_ITEM, "filename": "a\x00.png"}]), "cannot keep"),
        (_data(attachments=[{**ON_ITEM, "connection": 0}]), "not both"),
        (_data(attachments=[{**ON_ITEM, "item": None}]), "not both"),
        (_data(attachments=[{**ON_ITEM, "sha256": "b" * 64}]), "does not list"),
        (_data(attachments=[{**ON_ITEM, "cover": True}] * 2), "two covers"),
    ],
)
def test_a_wrong_manifest_is_refused(data: object, message: str) -> None:
    """Each with what is wrong."""
    with pytest.raises(InvalidBundleError, match=message):
        manifest_from_data(data)


def test_a_manifest_that_lists_too_much_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """So reading one is bounded."""
    monkeypatch.setattr(bundle_archive, "MAX_ARCHIVE_FILES", 0)
    with pytest.raises(InvalidBundleError, match="more than"):
        manifest_from_data(_data())


def test_files_can_only_go_on_what_the_bundle_holds() -> None:
    """A ref or a place that is not there is refused before anything is added."""
    on_connection = {"sha256": SHA, "filename": "b.png", "connection": 0}
    manifest = manifest_from_data(_data(attachments=[ON_ITEM, on_connection]))
    check_attachments(manifest, {"items": [{"ref": "disc"}], "connections": [{}]})
    for bundle in ({}, {"items": [{"ref": "disc"}]}, {"items": "x", "connections": 1}):
        with pytest.raises(InvalidBundleError, match="does not hold"):
            check_attachments(manifest, bundle)


@pytest.mark.parametrize(
    ("name", "ending"),
    [("a" * 300, "aaa"), ("a" * 300 + ".pdf", "a.pdf"), ("a." + "b" * 300, "bbb")],
)
def test_a_name_is_cut_before_its_ending(name: str, ending: str) -> None:
    """What only looks like an ending is cut like the rest."""
    short = short_name(name)
    assert len(short) == 255
    assert short.endswith(ending)
    assert short_name("note.txt") == "note.txt"
