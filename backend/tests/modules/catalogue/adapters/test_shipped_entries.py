"""Every shipped entry is something the app will actually accept."""

import json

from app.modules.catalogue.adapters.platform.file_entry_catalogue import (
    FileEntryCatalogue,
)
from app.modules.graph.domain.query import (
    ConnectionCondition,
    FieldCondition,
    parse_query,
    walk_conditions,
)
from app.modules.presets.application.pack import check_pack_item
from app.modules.presets.application.preset_definitions import check_definition
from app.shared_kernel.slug import slugify


async def test_every_preset_passes_the_presets_own_validation() -> None:
    """Every preset passes the presets own validation."""
    for entry in await FileEntryCatalogue().list_entries():
        for preset in entry.presets:
            item = {
                "kind": preset.kind,
                "label": preset.label,
                "description": preset.description,
                "definition": preset.definition,
            }
            check_pack_item(item)  # includes the 64 KiB limit (Countries)
            check_definition(preset.kind, preset.definition)
            assert len(json.dumps(preset.definition).encode()) < 64 * 1024


async def test_ids_are_unique_and_starter_slugs_are_normalised() -> None:
    """Ids are unique and starter slugs are normalised."""
    entries = await FileEntryCatalogue().list_entries()
    assert len({e.id for e in entries}) == len(entries)
    for entry in entries:
        slugs = [t.slug for t in entry.item_types]
        slugs += [t.slug for t in entry.relationship_types]
        assert len(set(slugs)) == len(slugs)
        assert all(slugify(s) == s for s in slugs)


async def test_every_collection_rule_parses_and_names_what_the_entry_installs() -> None:
    """A shipped rule is valid, and its fields are ones the entry's types have."""
    for entry in await FileEntryCatalogue().list_entries():
        schemas = [(t.slug, t.attributes_schema) for t in entry.item_types]
        schemas += [(t.slug, t.attributes_schema) for t in entry.relationship_types]
        fields = {
            (slug, key)
            for slug, schema in schemas
            for key in ((schema or {}).get("properties") or {})
        }
        slugs = {slug for slug, _ in schemas}
        for collection in entry.collections:
            assert collection.definition is not None
            query = parse_query(dict(collection.definition))
            for _, leaf in walk_conditions(query.where):
                assert (
                    not isinstance(leaf, FieldCondition)
                    or (
                        leaf.type,
                        leaf.key,
                    )
                    in fields
                ), (entry.id, leaf)
                if isinstance(leaf, ConnectionCondition):
                    assert leaf.relationship in slugs, (entry.id, leaf)
                    for _, detail in walk_conditions(leaf.details):
                        assert isinstance(detail, FieldCondition)
                        assert (detail.type, detail.key) in fields, (entry.id, detail)
