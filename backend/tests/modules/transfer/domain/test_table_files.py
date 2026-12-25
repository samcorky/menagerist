"""Finding the file a cell means among the ones in the zip."""

import pytest

from app.modules.transfer.domain.table_files import FileIndex, TableFile


def _index(*names: str) -> FileIndex:
    return FileIndex(TableFile(name=name, size=1) for name in names)


@pytest.mark.parametrize(
    "cell",
    [
        "sleeve.jpg",
        " SLEEVE.JPG ",
        "photos/sleeve.jpg",
        "photos\\sleeve.jpg",
        "./photos/sleeve.jpg",
        "discs/photos/Sleeve.jpg",
    ],
)
def test_a_name_is_found_without_its_case_or_folders(cell: str) -> None:
    """People write the name as they remember it, or as their computer shows it."""
    found = _index("discs/photos/Sleeve.JPG", "other.jpg").find(cell)
    assert isinstance(found, TableFile)
    assert found.name == "discs/photos/Sleeve.JPG"
    assert found.filename == "Sleeve.JPG"


def test_an_accent_is_the_same_however_it_is_stored() -> None:
    """A Mac stores an accented letter as two characters."""
    assert isinstance(_index("Café.jpg").find("Café.jpg"), TableFile)


def test_a_shared_name_needs_its_folder() -> None:
    """Guessing would put the wrong picture on the item."""
    index = _index("a/1.jpg", "b/1.jpg")
    assert index.find("1.jpg") == "2 files have this name, so write its folder too"
    found = index.find("b/1.jpg")
    assert isinstance(found, TableFile)
    assert found.name == "b/1.jpg"


def test_a_whole_name_wins_over_one_in_a_folder() -> None:
    """The one beside the CSV can only be named without a folder."""
    found = _index("a/1.jpg", "1.jpg").find("1.jpg")
    assert isinstance(found, TableFile)
    assert found.name == "1.jpg"


def test_names_that_differ_only_by_case_need_the_case() -> None:
    """Linux allows both, and they are different pictures."""
    index = _index("p/a.jpg", "p/A.JPG")
    found = index.find("p/A.JPG")
    assert isinstance(found, TableFile)
    assert found.name == "p/A.JPG"
    assert "only by case" in str(index.find("p/A.jpg"))


def test_a_missing_file_and_a_web_address_say_so() -> None:
    """The reason tells the person what to change."""
    index = _index("a/1.jpg")
    assert index.find("2.jpg") == "it is not in the zip"
    assert "web address" in str(index.find("https://example.com/2.jpg"))


def test_a_name_cannot_climb_out_of_the_zip() -> None:
    """Names are compared, never followed."""
    assert isinstance(_index("a/1.jpg").find("../../etc/passwd"), str)
