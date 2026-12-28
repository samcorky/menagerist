import pytest

from app.modules.graph.domain.type_settings import (
    EffectiveTypeSettings,
    TypeSettings,
    effective_settings,
)
from app.shared_kernel.errors import ValidationError

pytestmark = pytest.mark.fast


def test_a_type_with_no_choices_gets_the_defaults() -> None:
    """A type with no choices gets the defaults."""
    assert effective_settings(TypeSettings()) == EffectiveTypeSettings(
        source_picture=True,
        connections_first=False,
        card_fit="fill",
        card_style="standard",
        enrich_pictures=False,
        sources_panel=True,
    )


def test_each_setting_is_own_choice_else_parents_else_default() -> None:
    """Each setting is the type's choice, else its parent's, else the default."""
    parent = TypeSettings(
        connections_first=True,
        card_fit="fit",
        card_style="picture",
        source_picture=False,
    )
    child = TypeSettings(card_fit="fill", source_picture=True)

    result = effective_settings(child, parent)

    assert result == EffectiveTypeSettings(
        source_picture=True,
        connections_first=True,
        card_fit="fill",
        card_style="picture",
        enrich_pictures=False,
        sources_panel=True,
    )


def test_a_false_choice_overrides_a_true_default_and_parent() -> None:
    """A false choice overrides a true default and parent."""
    own = TypeSettings(source_picture=False)
    assert effective_settings(own).source_picture is False
    assert (
        effective_settings(
            TypeSettings(connections_first=False), TypeSettings(connections_first=True)
        ).connections_first
        is False
    )


def test_only_the_choices_made_are_stored() -> None:
    """Only the choices made are stored."""
    settings = TypeSettings(card_style="picture", source_picture=False)

    stored = settings.to_stored()

    assert stored == {"source_picture": False, "card_style": "picture"}
    assert TypeSettings.from_stored(stored) == settings
    assert TypeSettings.from_stored(None) == TypeSettings()


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"card_style": "banner"}, "settings/card_style must be standard or picture"),
        ({"card_fit": "stretch"}, "settings/card_fit must be fill or fit"),
        (
            {"connections_first": "yes"},
            "settings/connections_first must be true or false",
        ),
        ({"source_picture": 1}, "settings/source_picture must be true or false"),
        ({"enrich_pictures": "yes"}, "settings/enrich_pictures must be true or false"),
        ({"sources_panel": "no"}, "settings/sources_panel must be true or false"),
    ],
)
def test_a_value_outside_what_a_setting_allows_is_refused(
    kwargs: dict[str, object], message: str
) -> None:
    """A value outside what a setting allows is refused."""
    with pytest.raises(ValidationError, match=message):
        TypeSettings(**kwargs)  # type: ignore[arg-type]


def test_a_setting_this_version_does_not_know_is_refused() -> None:
    """A setting this version does not know is refused."""
    with pytest.raises(ValidationError, match="settings has no sparkle"):
        TypeSettings.from_stored({"sparkle": True})


def test_enriching_in_one_go_keeps_no_picture_unless_a_type_says_so() -> None:
    """Off by default; a subtype follows its parent's choice, and may choose itself."""
    parent = TypeSettings(enrich_pictures=True)

    assert effective_settings(TypeSettings()).enrich_pictures is False
    assert effective_settings(TypeSettings(), parent).enrich_pictures is True
    assert (
        effective_settings(TypeSettings(enrich_pictures=False), parent).enrich_pictures
        is False
    )


def test_the_sources_panel_shows_unless_a_type_or_its_parent_turns_it_off() -> None:
    """On by default; a parent's choice holds for its subtypes."""
    parent = TypeSettings(sources_panel=False)

    assert effective_settings(TypeSettings()).sources_panel is True
    assert effective_settings(TypeSettings(), parent).sources_panel is False
    assert effective_settings(TypeSettings(sources_panel=True), parent).sources_panel
