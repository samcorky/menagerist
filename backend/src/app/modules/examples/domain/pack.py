from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from app.modules.transfer.domain.bundle import (
    MAX_COLLECTION_NAME,
    MAX_CONNECTIONS,
    MAX_ITEMS,
    REF_PATTERN,
    REF_RULE,
    Bundle,
    preset_refs,
    split_ref,
)
from app.modules.transfer.domain.entity_kind import EntityKind
from app.modules.transfer.domain.errors import InvalidBundleError
from app.shared_kernel.slug import slugify

if TYPE_CHECKING:
    from collections.abc import Mapping

MAX_PRESETS = 50
MAX_TYPES = 50
MAX_VIEWS = 20

_MAX_COLLECTION_NAME = MAX_COLLECTION_NAME


@dataclass(kw_only=True, frozen=True, eq=False)
class PackLink:
    """A connection between one of this pack's items and an item of another pack.

    It exists only while both packs are installed. `source_ref` and `target_ref`
    are this pack's own refs, or `<with_pack>:<ref>` for the other pack's items.
    `type_ref` is one of this pack's own connection types.
    """

    with_pack: str
    source_ref: str
    target_ref: str
    type_ref: str
    attributes: dict[str, Any] = field(default_factory=dict)


@dataclass(kw_only=True, frozen=True, eq=False)
class PackSource:
    """An outside source one of this pack's item types is filled in from.

    `type_ref` is the pack's own item type. `mapping` sends the source's field names
    to the type's field keys, or to `name`, `description` or `tags`.
    """

    type_ref: str
    provider: str
    kind: str
    mapping: dict[str, str] = field(default_factory=dict)


@dataclass(kw_only=True, frozen=True, eq=False)
class PackCounts:
    """How many entities of each kind a pack holds, creates, or removed."""

    presets: int = 0
    relationship_types: int = 0
    item_types: int = 0
    items: int = 0
    connections: int = 0
    collections: int = 0
    views: int = 0


@dataclass(kw_only=True, frozen=True, eq=False)
class PackSummary:
    """A catalogue entry: what the Examples page lists."""

    id: str
    name: str
    description: str
    counts: PackCounts
    requires: tuple[str, ...] = ()
    links_with: tuple[str, ...] = ()


def _check_refs(section: str, refs: list[str]) -> None:
    for ref in refs:
        if not REF_PATTERN.match(ref):
            raise InvalidBundleError(f"{section} ref '{ref}' {REF_RULE}")
    if len(set(refs)) != len(refs):
        raise InvalidBundleError(f"{section} refs must be unique")


@dataclass(kw_only=True, frozen=True, eq=False)
class ExamplePack(Bundle):
    """A bundle that may need other packs, link to them and name sources.

    The content is the bundle's; `requires`, `links` and `sources` are what only a
    pack has.
    Validates its own references on construction.
    """

    requires: tuple[str, ...] = ()
    links: tuple[PackLink, ...] = ()
    sources: tuple[PackSource, ...] = ()

    def __post_init__(self) -> None:
        """Reject a pack whose references do not resolve or that is too large."""
        if not REF_PATTERN.match(self.id):
            raise InvalidBundleError(f"pack id '{self.id}' {REF_RULE}")
        self._check_requires()
        self._check_limits()
        _check_refs("preset", [p.ref for p in self.presets])
        _check_refs("connection type", [t.ref for t in self.relationship_types])
        _check_refs("item type", [t.ref for t in self.item_types])
        _check_refs("item", [i.ref for i in self.items])
        _check_refs("collection", [c.ref for c in self.collections])
        _check_refs("view", [v.ref for v in self.views])
        self._check_slugs()
        self._check_links()
        self._check_pack_links()
        self._check_collections()
        self._check_presets()
        self._check_sources()
        super().__post_init__()

    def _check_requires(self) -> None:
        for pack_id in self.requires:
            if not REF_PATTERN.match(pack_id):
                raise InvalidBundleError(f"required pack id '{pack_id}' {REF_RULE}")
            if pack_id == self.id:
                raise InvalidBundleError(f"pack '{self.id}' cannot require itself")
        for pack_id in set(self.requires):
            if self.requires.count(pack_id) > 1:
                raise InvalidBundleError(f"requires lists '{pack_id}' more than once")

    def _external(self, ref: str) -> tuple[str, str] | None:
        """Return `(pack id, local ref)` for a prefixed ref, else None."""
        pack_id, local = split_ref(ref)
        if pack_id is None:
            return None
        if pack_id not in self.requires:
            raise InvalidBundleError(
                f"ref '{ref}' names pack '{pack_id}', which is not in requires"
            )
        return pack_id, local

    def external_refs(self) -> frozenset[tuple[EntityKind, str, str]]:
        """Return every cross-pack reference as (kind, pack id, local ref)."""
        found: set[tuple[EntityKind, str, str]] = set()

        def add(kind: EntityKind, ref: str) -> None:
            external = self._external(ref)
            if external is not None:
                found.add((kind, *external))

        for type_ref in (i.type_ref for i in self.items if i.type_ref is not None):
            add(EntityKind.ITEM_TYPE, type_ref)
        for c in self.connections:
            add(EntityKind.ITEM, c.source_ref)
            add(EntityKind.ITEM, c.target_ref)
            add(EntityKind.RELATIONSHIP_TYPE, c.type_ref)
        for collection in self.collections:
            for ref in collection.item_refs:
                add(EntityKind.ITEM, ref)
        return frozenset(found)

    @property
    def link_targets(self) -> tuple[str, ...]:
        """The distinct packs this pack links with, in first-seen order."""
        return tuple(dict.fromkeys(link.with_pack for link in self.links))

    def link_item_refs(self) -> frozenset[tuple[str, str]]:
        """Return (pack id, local ref) for every item of another pack a link names."""
        found: set[tuple[str, str]] = set()
        for link in self.links:
            for ref in (link.source_ref, link.target_ref):
                pack_id, local = split_ref(ref)
                if pack_id is not None:
                    found.add((pack_id, local))
        return frozenset(found)

    def _check_pack_links(self) -> None:
        item_refs = {i.ref for i in self.items}
        relationship_refs = {t.ref for t in self.relationship_types}
        for link in self.links:
            self._check_link_pack(link)
            ends = (link.source_ref, link.target_ref)
            prefixed = sum(self._link_end(link, ref, item_refs) for ref in ends)
            if prefixed == 0:
                raise InvalidBundleError("a link must join an item of another pack")
            if link.source_ref == link.target_ref:
                raise InvalidBundleError("a link cannot join an item to itself")
            if link.type_ref not in relationship_refs:
                raise InvalidBundleError(
                    f"link has unknown type '{link.type_ref}'; use one of this "
                    + "pack's own connection types"
                )

    def _check_link_pack(self, link: PackLink) -> None:
        if not REF_PATTERN.match(link.with_pack):
            raise InvalidBundleError(f"link pack id '{link.with_pack}' {REF_RULE}")
        if link.with_pack == self.id:
            raise InvalidBundleError(f"pack '{self.id}' cannot link with itself")
        if link.with_pack in self.requires:
            raise InvalidBundleError(
                f"pack '{self.id}' links with '{link.with_pack}', which it "
                + "requires; use a normal connection instead"
            )

    @staticmethod
    def _link_end(link: PackLink, ref: str, item_refs: set[str]) -> bool:
        """Check one end of a link; return whether it is the other pack's."""
        pack_id, local = split_ref(ref)
        if pack_id is None:
            if local not in item_refs:
                raise InvalidBundleError(f"link has unknown item '{local}'")
            return False
        if pack_id != link.with_pack:
            raise InvalidBundleError(
                f"link ref '{ref}' names pack '{pack_id}', not '{link.with_pack}'"
            )
        return True

    def _check_limits(self) -> None:
        limits = (
            ("presets", len(self.presets), MAX_PRESETS),
            ("connection types", len(self.relationship_types), MAX_TYPES),
            ("item types", len(self.item_types), MAX_TYPES),
            ("items", len(self.items), MAX_ITEMS),
            ("connections", len(self.connections), MAX_CONNECTIONS),
            ("links", len(self.links), MAX_CONNECTIONS),
            ("views", len(self.views), MAX_VIEWS),
        )
        for name, count, limit in limits:
            if count > limit:
                raise InvalidBundleError(f"a pack may hold at most {limit} {name}")

    def _check_slugs(self) -> None:
        for types in (self.relationship_types, self.item_types):
            slugs = [t.slug for t in types]
            if any(slugify(s) != s or s == "" for s in slugs):
                raise InvalidBundleError(f"type slugs {REF_RULE}")
            if len(set(slugs)) != len(slugs):
                raise InvalidBundleError("type slugs must be unique within a pack")

    def _check_links(self) -> None:
        item_type_refs = {t.ref for t in self.item_types}
        item_refs = {i.ref for i in self.items}
        relationship_refs = {t.ref for t in self.relationship_types}
        for item in self.items:
            if item.type_ref is None:
                raise InvalidBundleError(f"item '{item.ref}' needs a type")
            if self._external(item.type_ref) is None and (
                item.type_ref not in item_type_refs
            ):
                raise InvalidBundleError(
                    f"item '{item.ref}' has unknown type '{item.type_ref}'"
                )
        for c in self.connections:
            if any(
                self._external(r) is None and r not in item_refs
                for r in (c.source_ref, c.target_ref)
            ):
                raise InvalidBundleError(
                    "a connection joins two items that are not in the pack"
                )
            if c.source_ref == c.target_ref:
                raise InvalidBundleError("a connection cannot join an item to itself")
            if self._external(c.type_ref) is None and (
                c.type_ref not in relationship_refs
            ):
                raise InvalidBundleError(f"connection has unknown type '{c.type_ref}'")

    def _check_collections(self) -> None:
        item_refs = {i.ref for i in self.items}
        for collection in self.collections:
            if not 1 <= len(collection.name.strip()) <= _MAX_COLLECTION_NAME:
                raise InvalidBundleError(
                    f"collection '{collection.ref}' needs a name of "
                    + f"1 to {_MAX_COLLECTION_NAME} characters"
                )
            refs = collection.item_refs
            if collection.definition is not None:
                if refs:
                    raise InvalidBundleError(
                        f"collection '{collection.ref}' has both items and a "
                        + "definition"
                    )
                continue
            if not refs:
                raise InvalidBundleError(
                    f"collection '{collection.ref}' has no items or definition"
                )
            if len(set(refs)) != len(refs):
                raise InvalidBundleError(
                    f"collection '{collection.ref}' lists an item twice"
                )
            unknown = [
                r for r in refs if self._external(r) is None and r not in item_refs
            ]
            if unknown:
                raise InvalidBundleError(
                    f"collection '{collection.ref}' has unknown item '{unknown[0]}'"
                )

    def _check_presets(self) -> None:
        used: set[str] = set()
        for schema in (
            *(t.attributes_schema for t in self.item_types),
            *(t.attributes_schema for t in self.relationship_types),
        ):
            used |= preset_refs(schema)
        missing = used - {p.ref for p in self.presets}
        if missing:
            raise InvalidBundleError(f"unknown preset '{sorted(missing)[0]}'")

    def _check_sources(self) -> None:
        item_type_refs = {t.ref for t in self.item_types}
        seen: set[tuple[str, str]] = set()
        for source in self.sources:
            if source.type_ref not in item_type_refs:
                raise InvalidBundleError(
                    f"source names unknown item type '{source.type_ref}'"
                )
            if (source.type_ref, source.provider) in seen:
                raise InvalidBundleError(
                    f"item type '{source.type_ref}' lists '{source.provider}' twice"
                )
            seen.add((source.type_ref, source.provider))

    @property
    def counts(self) -> PackCounts:
        """Counts of each section."""
        return PackCounts(
            presets=len(self.presets),
            relationship_types=len(self.relationship_types),
            item_types=len(self.item_types),
            items=len(self.items),
            connections=len(self.connections),
            collections=len(self.collections),
            views=len(self.views),
        )


def _defined_refs(pack: ExamplePack) -> dict[EntityKind, set[str]]:
    return {
        EntityKind.ITEM_TYPE: {t.ref for t in pack.item_types},
        EntityKind.RELATIONSHIP_TYPE: {t.ref for t in pack.relationship_types},
        EntityKind.ITEM: {i.ref for i in pack.items},
    }


def _check_cycles(packs: Mapping[str, ExamplePack]) -> None:
    done: set[str] = set()

    def visit(pack_id: str, path: list[str]) -> None:
        if pack_id in path:
            cycle = [*path[path.index(pack_id) :], pack_id]
            raise InvalidBundleError(f"pack dependency cycle: {' -> '.join(cycle)}")
        if pack_id in done:
            return
        for required in packs[pack_id].requires:
            visit(required, [*path, pack_id])
        done.add(pack_id)

    for pack_id in packs:
        visit(pack_id, [])


def _check_links(
    packs: Mapping[str, ExamplePack], defined: Mapping[str, dict[EntityKind, set[str]]]
) -> None:
    for pack in packs.values():
        for target in pack.link_targets:
            if target not in packs:
                raise InvalidBundleError(
                    f"pack {pack.id} links with {target}, which is not available"
                )
        for pack_id, ref in sorted(pack.link_item_refs()):
            if ref not in defined[pack_id][EntityKind.ITEM]:
                raise InvalidBundleError(
                    f"pack {pack.id} links to {pack_id}:{ref}, which {pack_id} "
                    + "does not define as an item"
                )


def validate_catalogue(packs: Mapping[str, ExamplePack]) -> None:
    """Check the references between packs.

    Every required pack must be present, requirements must not form a cycle, and
    every cross-pack reference must name something that pack defines, of that kind.
    Linked packs must be present too, and every item a link names must exist.

    Raises:
        InvalidBundleError: If any check fails.
    """
    for pack in packs.values():
        for required in pack.requires:
            if required not in packs:
                raise InvalidBundleError(
                    f"pack {pack.id} requires {required}, which is not available"
                )
    _check_cycles(packs)
    defined = {pack_id: _defined_refs(pack) for pack_id, pack in packs.items()}
    _check_links(packs, defined)
    for pack in packs.values():
        for kind, pack_id, ref in sorted(pack.external_refs()):
            if ref not in defined[pack_id][kind]:
                noun = kind.value.replace("_", " ")
                article = "an" if noun[0] == "i" else "a"
                what = f"pack {pack.id} refers to {pack_id}:{ref}"
                raise InvalidBundleError(
                    f"{what}, which {pack_id} does not define as {article} {noun}"
                )
