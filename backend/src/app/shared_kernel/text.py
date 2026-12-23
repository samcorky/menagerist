"""Text comparison shared by modules."""

import unicodedata


def matches_text(q: str | None, *fields: str | None) -> bool:
    """Whether `q` is blank or any field contains it, ignoring case and accents."""
    needle = fold((q or "").strip())
    return not needle or any(needle in fold(field) for field in fields if field)


# How well a hit matches, best first. A description never beats a title.
EXACT = 100
PREFIX = 80
WORD_PREFIX = 60
CONTAINS = 40
DESCRIPTION = 20
ELSEWHERE = 10


def words(text: str) -> list[str]:
    """The runs of letters and digits in `text`."""
    return "".join(c if c.isalnum() else " " for c in text).split()


def score(query: str, title: str, description: str | None = None) -> int:
    """Rate how well `title` and `description` match `query`; 0 means no match.

    Matching ignores case and accents. Anything other than the title and the
    description (an item's field values, say) is not scored here: a source that
    matched on it reports `ELSEWHERE` itself. The popup ranks hits with this, and an
    item list sorted by relevance orders by it (in SQL, held to the same rules by
    `shared/contracts/search-relevance.json`).
    """
    needle = fold(query.strip())
    if not needle:
        return 0
    folded = fold(title)
    if folded == needle:
        return EXACT
    if folded.startswith(needle):
        return PREFIX
    if any(word.startswith(needle) for word in words(folded)):
        return WORD_PREFIX
    if needle in folded:
        return CONTAINS
    if description and needle in fold(description):
        return DESCRIPTION
    return 0


def fold(text: str) -> str:
    """Casefold `text` and strip combining accents, so `Café` matches `cafe`."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()
