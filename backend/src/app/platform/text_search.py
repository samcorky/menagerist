"""The text filter behind a list's `q`: contains, ignoring case and accents.

The in-memory twin is `app.shared_kernel.text.fold`.
"""

from typing import TYPE_CHECKING

from sqlalchemy import Float, and_, func, literal, or_

from app.shared_kernel.text import (
    MIN_FUZZY_LENGTH,
    fuzzy_length,
    fuzzy_threshold,
    numbered_words,
)

if TYPE_CHECKING:
    from sqlalchemy import ColumnElement, SQLColumnExpression

LIKE_ESCAPE = "\\"


def contains_pattern(q: str) -> str:
    """Return a contains-pattern for `q` with LIKE wildcards escaped."""
    escaped = q.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2)
    escaped = escaped.replace("%", LIKE_ESCAPE + "%").replace("_", LIKE_ESCAPE + "_")
    return f"%{escaped}%"


def has_numbers(
    folded_column: SQLColumnExpression[str] | SQLColumnExpression[str | None],
    q: str,
) -> list[ColumnElement[bool]]:
    """Conditions that every number in `q` is a whole word of `folded_column`.

    `folded_column` is already lower-case and without accents. A close match must hold
    each number exactly (`numbered_words`), as `is_fuzzy_match` requires in memory.
    """
    return [
        folded_column.op("~", is_comparison=True)(
            f"(^|[^[:alnum:]]){word}($|[^[:alnum:]])"
        )
        for word in numbered_words(q)
    ]


def contains_any(
    q: str | None,
    *columns: SQLColumnExpression[str] | SQLColumnExpression[str | None],
    close: tuple[SQLColumnExpression[str] | SQLColumnExpression[str | None], ...] = (),
) -> ColumnElement[bool] | None:
    """A filter keeping rows where any column contains `q`; None when `q` is blank.

    A name or label goes in `close` rather than `columns` to be found despite a typo
    too, as `is_fuzzy_match` does in memory.
    """
    needle = (q or "").strip()
    if not needle:
        return None
    pattern = contains_pattern(needle)
    clauses = [unaccent_ilike(column, pattern) for column in (*columns, *close)]
    if fuzzy_length(needle) >= MIN_FUZZY_LENGTH:
        bar = literal(fuzzy_threshold(fuzzy_length(needle)), type_=Float(24))
        clauses.extend(
            and_(
                func.word_similarity(func.unaccent(needle), func.unaccent(column))
                >= bar,
                *has_numbers(func.lower(func.unaccent(column)), needle),
            )
            for column in close
        )
    return or_(*clauses)


def unaccent_ilike(
    column: SQLColumnExpression[str] | SQLColumnExpression[str | None],
    pattern: str,
) -> ColumnElement[bool]:
    """Case- and accent-insensitive LIKE of `column` against an escaped `pattern`."""
    return func.unaccent(column).ilike(func.unaccent(pattern), escape=LIKE_ESCAPE)
