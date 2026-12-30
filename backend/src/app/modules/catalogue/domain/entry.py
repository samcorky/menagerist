"""A catalogue entry: presets, or types and collections, for a person to install."""

from dataclasses import dataclass
from enum import StrEnum

from app.modules.catalogue.domain.errors import InvalidEntryError
from app.modules.transfer.domain.bundle import (
    Bundle,
    BundleCollection,
    BundleItemType,
    BundlePreset,
    BundleRelationshipType,
    unportable_condition,
)
from app.modules.transfer.domain.errors import InvalidBundleError


class EntrySection(StrEnum):
    """Where an entry is shown, and what kind of thing it installs."""

    CHOICE_LIST = "choice_list"
    FIELD = "field"
    FIELD_GROUP = "field_group"
    STARTER_TYPES = "starter_types"
    UNIT_LIST = "unit_list"


@dataclass(kw_only=True, frozen=True, eq=False)
class CatalogueEntry:
    """Something a person can install: presets, or types and smart collections.

    A collection comes only with types, as its rule names them, and is always smart:
    an entry holds no items to put on a manual one.
    """

    id: str
    title: str
    description: str
    section: EntrySection
    presets: tuple[BundlePreset, ...] = ()
    item_types: tuple[BundleItemType, ...] = ()
    relationship_types: tuple[BundleRelationshipType, ...] = ()
    collections: tuple[BundleCollection, ...] = ()

    def __post_init__(self) -> None:
        """Reject an empty entry, presets mixed with types, or a bad collection."""
        types = bool(self.item_types or self.relationship_types)
        if not self.presets and not types:
            raise InvalidEntryError(f"entry '{self.id}' has nothing to install")
        if self.presets and types:
            raise InvalidEntryError(f"entry '{self.id}' mixes presets with types")
        if self.collections and not types:
            raise InvalidEntryError(f"entry '{self.id}' has collections but no types")
        for collection in self.collections:
            self._check_collection(collection)
        try:
            self.bundle()
        except InvalidBundleError as exc:
            raise InvalidEntryError(f"entry '{self.id}': {exc}") from exc

    def _check_collection(self, collection: BundleCollection) -> None:
        where = f"entry '{self.id}' collection '{collection.name}'"
        if collection.definition is None:
            raise InvalidEntryError(f"{where} needs a rule")
        found = unportable_condition(collection.definition)
        if found is not None:
            path, reason = found
            raise InvalidEntryError(f"{where}: {reason} (at '{path}')")

    def bundle(self) -> Bundle:
        """Return what the entry installs, as a bundle to plan and apply."""
        return Bundle(
            id=self.id,
            presets=self.presets,
            relationship_types=self.relationship_types,
            item_types=self.item_types,
            collections=self.collections,
        )
