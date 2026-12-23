"""Text comparison shared by modules."""

import unicodedata


def matches_text(
    q: str | None, *fields: str | None, close: tuple[str | None, ...] = ()
) -> bool:
    """Whether `q` is blank or any field contains it, ignoring case and accents.

    A name or label goes in `close` rather than `fields` to be found despite a typo
    too (`is_fuzzy_match`): "hobit" finds "The Hobbit".
    """
    needle = fold((q or "").strip())
    if not needle:
        return True
    names = [field for field in (*fields, *close) if field]
    return any(needle in fold(field) for field in names) or any(
        is_fuzzy_match(q or "", field) for field in close if field
    )


# How well a hit matches, best first. A description never beats a title.
EXACT = 100
PREFIX = 80
WORD_PREFIX = 60
CONTAINS = 40
# A name close to the text without holding it (a typo): found only by fuzzy matching.
FUZZY = 30
DESCRIPTION = 20
ELSEWHERE = 10


def words(text: str) -> list[str]:
    """The runs of letters and digits in `text`."""
    return "".join(c if c.isalnum() else " " for c in text).split()


# Fuzzy matching starts at this many letters: fewer have too few trigrams to tell a typo
# from a different word, and numbers are not typos of one another ("0.25" and "25").
MIN_FUZZY_LENGTH = 4
# How alike a name must be, as `word_similarity`. A short query shares its padded first
# trigrams with any name that starts alike ("cafe" and "Casablanca" reach 0.4), so it
# must be 3/5 close; from `LONG_FUZZY_LENGTH` characters, 2/5 is enough ("futyre" and
# "Back to the Future" are 0.43). They are whole fractions so no float rounding can
# disagree with the database at the boundary.
LONG_FUZZY_LENGTH = 6
_SHORT_THRESHOLD = (3, 5)
_LONG_THRESHOLD = (2, 5)
# The loosest of them: what Postgres's index operator `<%` is set to (the exact bar is
# then checked on what it finds).
FUZZY_THRESHOLD = 0.4


def fuzzy_length(query: str) -> int:
    """How many letters `query` has: its length as fuzzy matching sees it."""
    return sum(char.isalpha() for char in query)


def numbered_words(query: str) -> list[str]:
    """The words of `query` that hold a digit, folded.

    A number is never a typo: "Episode 3" must not find "Episode 2", so a fuzzy match
    has every one of these in the name as a whole word.
    """
    return [w for w in words(fold(query)) if any(char.isdigit() for char in w)]


def fuzzy_threshold(length: int) -> float:
    """The `word_similarity` a query of `length` characters must reach."""
    numerator, denominator = _threshold_of(length)
    return numerator / denominator


def _threshold_of(length: int) -> tuple[int, int]:
    return _SHORT_THRESHOLD if length < LONG_FUZZY_LENGTH else _LONG_THRESHOLD


def _trigrams(text: str) -> list[str]:
    """The trigrams of folded `text` in order, as `pg_trgm` makes them.

    Each word is padded with two spaces before and one after, so the start and the
    end of a word count.
    """
    found: list[str] = []
    for word in words(text):
        padded = f"  {word} "
        found.extend(padded[i : i + 3] for i in range(len(padded) - 2))
    return found


def is_fuzzy_match(query: str, title: str) -> bool:
    """Whether `query` is close to some run of words in `title`, as `pg_trgm` rates it.

    This is `word_similarity(query, title) >= fuzzy_threshold(fuzzy_length(query))`: the
    trigrams of `query` against the best run of consecutive trigrams of `title`, as
    shared over all of both. It is what makes "hobit" find "The Hobbit". Both are
    folded here, and Postgres is held to the same answers by
    `shared/contracts/search-relevance.json`.
    """
    length = fuzzy_length(query)
    if length < MIN_FUZZY_LENGTH:
        return False
    if not set(numbered_words(query)) <= set(words(fold(title))):
        return False
    numerator, denominator = _threshold_of(length)
    wanted = set(_trigrams(fold(query.strip())))
    sequence = _trigrams(fold(title))
    for start, first in enumerate(sequence):
        if first not in wanted:
            continue
        seen: set[str] = set()
        for trigram in sequence[start:]:
            seen.add(trigram)
            shared = len(wanted & seen)
            union = len(wanted | seen)
            if shared * denominator >= union * numerator:
                return True
    return False


def score(
    query: str,
    title: str,
    description: str | None = None,
    *,
    fuzzy: bool = False,
) -> int:
    """Rate how well `title` and `description` match `query`; 0 means no match.

    Matching ignores case and accents. Anything other than the title and the
    description (an item's field values, say) is not scored here: a source that
    matched on it reports `ELSEWHERE` itself. The popup ranks hits with this, and an
    item list sorted by relevance orders by it (in SQL, held to the same rules by
    `shared/contracts/search-relevance.json`). With `fuzzy`, a title close to the
    query (a typo) rates `FUZZY`, between a title that contains it and a description
    that does; the popup does not match that loosely, so it leaves this off.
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
    if fuzzy and is_fuzzy_match(query, folded):
        return FUZZY
    if description and needle in fold(description):
        return DESCRIPTION
    return 0


def fold(text: str) -> str:
    """Casefold `text` and strip combining accents, so `Café` matches `cafe`."""
    decomposed = unicodedata.normalize("NFD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()
