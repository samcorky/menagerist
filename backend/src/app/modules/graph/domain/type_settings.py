from dataclasses import dataclass
from typing import Any, Final, Literal, get_args

from app.shared_kernel.errors import ValidationError

CardFit = Literal["fill", "fit"]
CardStyle = Literal["standard", "picture"]

CARD_FITS: Final[tuple[str, ...]] = get_args(CardFit)
CARD_STYLES: Final[tuple[str, ...]] = get_args(CardStyle)


@dataclass(frozen=True, kw_only=True)
class TypeSettings:
    """How an item type looks and behaves, apart from the fields it defines.

    Each setting is the type's own choice, or `None` to leave it to the parent type and
    then to the default. Only the choices a type has made are stored.
    """

    # Whether cards show a picture a source offers when an item has no cover of its own.
    source_picture: bool | None = None
    # Whether an item's page shows its connections before its fields.
    connections_first: bool | None = None
    # Whether a card crops its picture to fill it, or shows the whole picture inside it.
    card_fit: CardFit | None = None
    # Whether a card is the usual one, or the picture alone with the name over it.
    card_style: CardStyle | None = None
    # Whether enriching in one go also keeps a source's picture as an item's cover.
    enrich_pictures: bool | None = None
    # Whether an item's page shows what its linked sources said, with buttons to add it.
    sources_panel: bool | None = None

    def __post_init__(self) -> None:
        """Reject a value outside what a setting allows."""
        for name in (
            "source_picture",
            "connections_first",
            "enrich_pictures",
            "sources_panel",
        ):
            value = getattr(self, name)
            if value is not None and not isinstance(value, bool):
                raise ValidationError(f"settings/{name} must be true or false")
        for name, allowed in (("card_fit", CARD_FITS), ("card_style", CARD_STYLES)):
            value = getattr(self, name)
            if value is not None and value not in allowed:
                raise ValidationError(f"settings/{name} must be {' or '.join(allowed)}")

    @classmethod
    def from_stored(cls, data: dict[str, Any] | None) -> TypeSettings:
        """Read the stored choices; a key this version does not know is refused."""
        data = data or {}
        unknown = sorted(set(data) - set(cls.__dataclass_fields__))
        if unknown:
            raise ValidationError(f"settings has no {', '.join(unknown)}")
        return cls(**data)

    def to_stored(self) -> dict[str, Any]:
        """The choices made, and only those, for storage."""
        return {
            name: value
            for name in self.__dataclass_fields__
            if (value := getattr(self, name)) is not None
        }


@dataclass(frozen=True, kw_only=True)
class EffectiveTypeSettings:
    """What a type does once its parent's choices and the defaults are applied."""

    source_picture: bool
    connections_first: bool
    card_fit: CardFit
    card_style: CardStyle
    enrich_pictures: bool
    sources_panel: bool


def effective_settings(
    own: TypeSettings, parent: TypeSettings | None = None
) -> EffectiveTypeSettings:
    """Resolve each setting: the type's choice, else its parent's, else the default."""
    inherited = parent or TypeSettings()

    def pick[T](mine: T | None, theirs: T | None, default: T) -> T:
        if mine is not None:
            return mine
        return theirs if theirs is not None else default

    return EffectiveTypeSettings(
        source_picture=pick(own.source_picture, inherited.source_picture, True),
        connections_first=pick(
            own.connections_first, inherited.connections_first, False
        ),
        card_fit=pick(own.card_fit, inherited.card_fit, "fill"),
        card_style=pick(own.card_style, inherited.card_style, "standard"),
        enrich_pictures=pick(own.enrich_pictures, inherited.enrich_pictures, False),
        sources_panel=pick(own.sources_panel, inherited.sources_panel, True),
    )
