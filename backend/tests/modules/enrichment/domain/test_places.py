"""Places a source names without saying where they are."""

from app.modules.enrichment.domain.places import ChosenPlace, needs_lookup, with_places

TRURO = ChosenPlace(lat=50.2632, lon=-5.051, label="Truro, Cornwall, England")
POINT = {"lat": 50.2632, "lon": -5.051, "label": "Truro, Cornwall, England"}


def test_only_a_named_place_without_a_point_needs_looking_up() -> None:
    """A point, a bare string or nothing is left as it is."""
    assert needs_lookup({"label": "Truro"})
    assert not needs_lookup(POINT)
    assert not needs_lookup({"label": ""})
    assert not needs_lookup("Truro")
    assert not needs_lookup(None)


def test_the_chosen_place_stands_in_for_the_name() -> None:
    """The rest of the record is untouched."""
    fields = {"birth_place": {"label": "Truro"}, "name": "Ann"}

    assert with_places(fields, {"birth_place": TRURO}) == {
        "birth_place": POINT,
        "name": "Ann",
    }


def test_a_choice_never_replaces_anything_else() -> None:
    """A point the source gives stands."""
    fields = {"birth_place": {"lat": 1.0, "lon": 2.0, "label": "Truro"}, "name": "Ann"}

    assert with_places(fields, {"birth_place": TRURO, "name": TRURO}) == fields


def test_a_choice_for_a_field_the_record_lacks_is_ignored() -> None:
    """The record may have changed since the choice."""
    assert with_places({"name": "Ann"}, {"birth_place": TRURO}) == {"name": "Ann"}


def test_a_chosen_place_brings_the_address_parts_the_lookup_stated() -> None:
    """Only the ones it said, so nothing empty is kept."""
    chosen = ChosenPlace(lat=1, lon=2, label="Truro", country="United Kingdom")

    found = with_places({"born": {"label": "Truro"}}, {"born": chosen})

    assert found["born"] == {
        "lat": 1,
        "lon": 2,
        "label": "Truro",
        "country": "United Kingdom",
    }
