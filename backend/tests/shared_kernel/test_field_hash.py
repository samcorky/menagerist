"""A stable digest of a value, so a value can be recognised later without keeping it."""

import re

import pytest

from app.shared_kernel.field_hash import value_hash


def test_the_digest_is_hex_of_a_fixed_length() -> None:
    """Whatever the value, the digest looks the same."""
    assert re.fullmatch(r"[0-9a-f]{64}", value_hash("Dune"))
    assert len(value_hash(["a"] * 500)) == len(value_hash(None))


def test_equal_values_have_equal_digests_whatever_the_key_order() -> None:
    """A dictionary has no order, so it does not matter in the digest."""
    assert value_hash({"a": 1, "b": [1, 2]}) == value_hash({"b": [1, 2], "a": 1})


def test_different_values_have_different_digests() -> None:
    """A change of any kind is a different digest."""
    assert value_hash("Dune") != value_hash("dune")
    assert value_hash(None) != value_hash("")
    assert value_hash(True) != value_hash(1)


def test_a_list_is_order_sensitive() -> None:
    """The same items in another order are another value."""
    assert value_hash(["a", "b"]) != value_hash(["b", "a"])


def test_a_number_and_its_text_differ_but_a_whole_float_is_the_int() -> None:
    """412 and "412" are different values, but 412.0 and 412 are the same number."""
    assert value_hash(412) != value_hash("412")
    assert value_hash(412.0) == value_hash(412)
    assert value_hash(4.5) != value_hash(4)


def test_a_value_that_is_not_data_is_refused() -> None:
    """Only values that can be stored as JSON have a digest."""
    with pytest.raises(TypeError):
        value_hash(object())


def test_a_places_outline_does_not_make_it_a_different_value() -> None:
    """A source that gives the point alone still agrees with the kept place."""
    place = {"lat": 1.0, "lon": 2.0, "label": "Town"}

    assert value_hash(place | {"area": [[[[0, 0]]]]}) == value_hash(place)
    assert value_hash({"area": 1}) != value_hash({})


def test_a_places_address_parts_do_not_make_it_a_different_place() -> None:
    """A place picked again gains them, and nobody has changed it."""
    bare = {"lat": 41.9, "lon": -87.6, "label": "Chicago"}

    assert value_hash(bare) == value_hash(
        {**bare, "country": "United States", "city": "Chicago"}
    )
