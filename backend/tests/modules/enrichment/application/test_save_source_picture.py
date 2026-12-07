"""SaveSourcePicture: keep a source's picture as an item's own file."""

import uuid
from dataclasses import dataclass

import pytest

from app.modules.enrichment.adapters.platform.in_memory_item_types import (
    InMemoryItemTypes,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.permissions import EnrichmentPermission
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.application.save_source_picture import (
    SaveSourcePicture,
    SaveSourcePictureCommand,
)
from app.modules.enrichment.domain.errors import (
    ItemNotFoundError,
    PicturesNotSavableError,
    ProviderDisabledError,
)
from app.modules.enrichment.domain.provider import (
    ProviderImage,
    ProviderInfo,
    RecordKind,
)
from app.modules.enrichment.ports.item_pictures import SavedPicture
from app.modules.enrichment.ports.item_types import ItemType
from app.shared_kernel.access import Content
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor
from app.shared_kernel.errors import ForbiddenError, NotFoundError

ALICE = Actor(id=uuid.UUID(int=0xA1), roles=frozenset({"member"}))
ITEM = uuid.UUID(int=0x10)
KINDS = (RecordKind(key="movie", label="Films"),)


@dataclass
class _Saved:
    item_id: uuid.UUID
    picture: SavedPicture
    field_key: str | None
    as_cover: bool


class _Pictures:
    """Records what was kept, and answers with a made-up file id."""

    def __init__(self) -> None:
        self.saved: list[_Saved] = []

    async def save(
        self,
        actor: Actor,
        item_id: uuid.UUID,
        picture: SavedPicture,
        *,
        field_key: str | None,
        as_cover: bool,
    ) -> uuid.UUID:
        self.saved.append(_Saved(item_id, picture, field_key, as_cover))
        return uuid.UUID(int=0xF1)


def _provider(*, saveable: bool) -> InMemoryEnrichmentProvider:
    provider = InMemoryEnrichmentProvider(
        ProviderInfo(
            key="films",
            label="Film database",
            kinds=KINDS,
            pictures_saveable=saveable,
        ),
        {"movie": {"m1": ("Back to the Future", {})}},
    )
    provider.images["poster"] = ProviderImage(content_type="image/jpeg", data=b"small")
    provider.large_images["poster"] = ProviderImage(
        content_type="image/jpeg", data=b"large"
    )
    return provider


def _use_case(
    provider: InMemoryEnrichmentProvider,
    pictures: _Pictures,
    *,
    enabled: bool = True,
    guard: InMemoryAccessGuard | None = None,
    owner: uuid.UUID = ALICE.id,
) -> SaveSourcePicture:
    items = InMemoryItemTypes()
    items.add_item(owner, ITEM, ItemType(type=None))
    return SaveSourcePicture(
        guard or InMemoryAccessGuard(),
        ProviderRegistry([provider]),
        InMemoryProviderSettings(["films"] if enabled else []),
        pictures,
        items,
    )


def _command(**over: object) -> SaveSourcePictureCommand:
    fields: dict[str, object] = {
        "item_id": ITEM,
        "provider": "films",
        "ref": "poster",
        "field_key": None,
        "as_cover": False,
    }
    return SaveSourcePictureCommand(**{**fields, **over})  # type: ignore[arg-type]


async def test_the_large_picture_is_kept_as_the_items_own_file() -> None:
    """What is saved is the large version, named for its source, with its type."""
    pictures = _Pictures()

    file_id = await _use_case(_provider(saveable=True), pictures).handle(
        _command(field_key="box", as_cover=True), ALICE
    )

    assert file_id == uuid.UUID(int=0xF1)
    [saved] = pictures.saved
    assert saved.item_id == ITEM
    assert (saved.field_key, saved.as_cover) == ("box", True)
    assert saved.picture.data == b"large"
    assert saved.picture.content_type == "image/jpeg"
    assert saved.picture.filename == "Film database poster.jpg"
    assert saved.picture.provider == "films"
    assert saved.picture.ref == "poster"


@pytest.mark.parametrize(
    ("content_type", "name"),
    [
        ("image/png", "Film database poster.png"),
        ("image/webp", "Film database poster.webp"),
        ("image/gif", "Film database poster.gif"),
    ],
)
async def test_the_file_name_ends_as_its_type_does(
    content_type: str, name: str
) -> None:
    """The extension follows the picture's type, not the reference's."""
    provider = _provider(saveable=True)
    provider.large_images["poster"] = ProviderImage(
        content_type=content_type, data=b"x"
    )
    pictures = _Pictures()

    await _use_case(provider, pictures).handle(_command(), ALICE)

    assert pictures.saved[0].picture.filename == name


async def test_a_source_that_does_not_allow_saving_is_never_asked() -> None:
    """Its pictures are shown, not kept, and the source is not even fetched from."""
    provider = _provider(saveable=False)
    pictures = _Pictures()

    with pytest.raises(PicturesNotSavableError):
        await _use_case(provider, pictures).handle(_command(), ALICE)

    assert pictures.saved == []
    assert provider.calls == 0


async def test_a_source_that_is_off_cannot_be_saved_from() -> None:
    """The same rule as showing its pictures."""
    pictures = _Pictures()

    with pytest.raises(ProviderDisabledError):
        await _use_case(_provider(saveable=True), pictures, enabled=False).handle(
            _command(), ALICE
        )

    assert pictures.saved == []


async def test_a_picture_the_source_lacks_is_not_found_and_nothing_is_kept() -> None:
    """A missing picture is the source's not-found, passed on."""
    pictures = _Pictures()

    with pytest.raises(NotFoundError):
        await _use_case(_provider(saveable=True), pictures).handle(
            _command(ref="gone"), ALICE
        )

    assert pictures.saved == []


async def test_saving_needs_the_permission_to_write_sources() -> None:
    """It is a write, so a read-only actor is refused."""
    guard = InMemoryAccessGuard(deny=True)
    pictures = _Pictures()

    with pytest.raises(ForbiddenError):
        await _use_case(_provider(saveable=True), pictures, guard=guard).handle(
            _command(), ALICE
        )

    assert pictures.saved == []
    assert SaveSourcePicture.access == Content(EnrichmentPermission.SOURCE_WRITE)


async def test_an_item_that_is_not_theirs_is_refused_before_the_source_is_asked() -> (
    None
):
    """Nothing is fetched for an item the person cannot see."""
    provider = _provider(saveable=True)
    pictures = _Pictures()

    with pytest.raises(ItemNotFoundError):
        await _use_case(provider, pictures, owner=uuid.UUID(int=0xB2)).handle(
            _command(), ALICE
        )

    assert pictures.saved == []
    assert provider.calls == 0
