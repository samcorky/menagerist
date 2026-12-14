"""Reading the parts of a TVmaze reply that several kinds of record share."""

import html
import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.adapters.providers._values import string_or_none
from app.modules.enrichment.domain.provider import Candidate, RelatedRecords

if TYPE_CHECKING:
    from collections.abc import Mapping

SITE: Final = "https://www.tvmaze.com"
PICTURE_HOST: Final = "static.tvmaze.com"
PICTURES: Final = f"https://{PICTURE_HOST}/uploads/images"
# A picture is kept as its folder and file name, the size left out; `w~` marks a
# wide one (an episode's still), whose small size is named differently.
_PICTURE_ADDRESS: Final = re.compile(
    re.escape(PICTURES)
    + r"/(medium_portrait|medium_landscape|original_untouched)"
    + r"/([0-9]{1,8})/([0-9]{1,10}\.(?:jpg|png))"
)
_TAGS: Final = re.compile(r"<[^>]*>")
_BREAKS: Final = re.compile(r"</p>|<br\s*/?>", re.IGNORECASE)


def as_object(value: object) -> dict[str, object]:
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list[object]:
    return value if isinstance(value, list) else []


def embedded(body: Mapping[str, object], name: str) -> list[dict[str, object]]:
    return [
        as_object(entry)
        for entry in as_list(as_object(body.get("_embedded")).get(name))
    ]


def named(value: object) -> str | None:
    return string_or_none(as_object(value).get("name"))


def plain(value: object) -> str | None:
    """A summary as text: TVmaze writes it as a little HTML."""
    marked = string_or_none(value)
    if marked is None:
        return None
    text = html.unescape(_TAGS.sub("", _BREAKS.sub("\n", marked)))
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return "\n".join(line for line in lines if line) or None


def picture_ref(image: object) -> str | None:
    address = string_or_none(as_object(image).get("medium"))
    found = _PICTURE_ADDRESS.fullmatch(address) if address else None
    if found is None:
        return None
    wide = "w~" if found.group(1) == "medium_landscape" else ""
    return f"{wide}{found.group(2)}~{found.group(3)}"


def page_url(kind: str, number: object) -> str:
    return f"{SITE}/{'shows' if kind == 'tv' else 'people'}/{number}"


def network(body: Mapping[str, object]) -> dict[str, object]:
    """Where a series is shown: its television network, or its streaming service."""
    return as_object(body.get("network")) or as_object(body.get("webChannel"))


def country(value: object) -> str | None:
    return named(as_object(value).get("country"))


def group(
    key: str,
    label: str,
    kind: str,
    records: list[Candidate | None],
    *,
    length: int,
    counted: bool = False,
) -> RelatedRecords:
    once: dict[str, Candidate] = {}
    for record in records:
        if record is not None:
            once.setdefault(record.external_id, record)
    return RelatedRecords(
        key=key,
        label=label,
        kind=kind,
        records=tuple(once.values())[:length],
        total=len(once) if counted and len(once) > length else None,
    )
