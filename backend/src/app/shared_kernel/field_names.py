"""Finding the field a name means, for imports and for enrichment alike.

A spreadsheet header, a source's field name and a field's key or title are written
differently ("Signed-On", `signed_on`, "Signed on") but mean the same thing. This is
the one definition of "the same name".
"""

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping


def plain(text: str) -> str:
    """Return `text` in lower case without spaces, hyphens and underscores."""
    return re.sub(r"[\s_-]+", "", text).casefold()


def name_index(
    fields: Iterable[tuple[str, str]],
    aliases: Mapping[str, Iterable[str]] | None = None,
) -> dict[str, str]:
    """Return each plain name and the key it finds.

    `fields` are `(key, title)` pairs. A key is matched first, then a title, then an
    alias (`aliases` maps a target to the other names it goes by); where two things
    share a name, the first of these wins.
    """
    fields = list(fields)
    found: dict[str, str] = {}
    for key, _title in fields:
        found.setdefault(plain(key), key)
    for key, title in fields:
        found.setdefault(plain(title), key)
    for target, names in (aliases or {}).items():
        for name in names:
            found.setdefault(plain(name), target)
    return found
