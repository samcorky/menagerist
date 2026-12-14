"""The sources this server is wired with, taken together."""

from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_provider_registry,
)
from app.modules.enrichment.application.look_up_records import MAX_KINDS


def test_one_lookup_can_name_every_kind_every_source_has() -> None:
    """The Sources page asks for all of them at once when they are all on."""
    kinds = [
        (provider.info.key, kind.key)
        for provider in get_provider_registry().all()
        for kind in provider.info.kinds
    ]

    assert len(kinds) <= MAX_KINDS
