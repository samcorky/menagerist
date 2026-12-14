"""The sources this server is wired with, taken together.

`shared/contracts/source-kinds.json` is read by this test and by
`frontend/tests/sources-view.test.ts`, which places each kind in the Sources page's
groups.
"""

import json

from app.modules.enrichment.adapters.api.shared_dependencies import (
    get_provider_registry,
)
from app.modules.enrichment.application.look_up_records import MAX_KINDS
from app.platform.shared_data import shared_data_path


def test_one_lookup_can_name_every_kind_every_source_has() -> None:
    """The Sources page asks for all of them at once when they are all on."""
    kinds = [
        (provider.info.key, kind.key)
        for provider in get_provider_registry().all()
        for kind in provider.info.kinds
    ]

    assert len(kinds) <= MAX_KINDS


def test_every_kind_is_in_the_shared_list() -> None:
    """So the Sources page's groups are kept up as sources are added."""
    wired = {
        kind.key
        for provider in get_provider_registry().all()
        for kind in provider.info.kinds
    }
    listed = json.loads(shared_data_path("contracts/source-kinds.json").read_bytes())

    assert wired == set(listed)
