"""A TMDB series' seasons and episodes, as records of their own.

TMDB numbers them within their series, so a season is known as `series-season` and an
episode as `series-season-episode`. One request reads a series with one of its seasons.
"""

import re
from typing import TYPE_CHECKING, Final

from app.modules.enrichment.adapters.providers._values import (
    shorten,
    string_or_none,
    whole_number,
    without_summary,
    year_of,
)
from app.modules.enrichment.domain.provider import (
    Candidate,
    RelatedRecords,
    SourceRecord,
)

if TYPE_CHECKING:
    from collections.abc import Mapping

SITE: Final = "https://www.themoviedb.org"
# A picture's file name without its leading slash: the only thing put in the address.
PICTURE_REF: Final = re.compile(r"[A-Za-z0-9_-]{1,60}\.(?:jpg|png)")
# A daily show's season runs to hundreds. A page lists this many, and says how many
# there are when that is not all of them.
_LENGTH: Final = 500


def picture_ref(path: object) -> str | None:
    """A picture's file name from the path TMDB gives (`/abc.jpg`), if it is plain."""
    name = string_or_none(path)
    name = name.lstrip("/") if name else None
    return name if name and PICTURE_REF.fullmatch(name) else None


def _objects(value: object) -> list[dict[str, object]]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def seasons_of(show: Mapping[str, object]) -> list[dict[str, object]]:
    """The seasons a series record lists; season 0 is its specials."""
    return _objects(show.get("seasons"))


def season_of(show: Mapping[str, object], number: int) -> dict[str, object] | None:
    """The listed season `number`, or None."""
    for season in seasons_of(show):
        if whole_number(season.get("season_number")) == number:
            return season
    return None


def episodes_of(show: Mapping[str, object], number: int) -> list[dict[str, object]]:
    """The episodes of season `number`, read along with the series."""
    season = show.get(f"season/{number}")
    return _objects(season.get("episodes")) if isinstance(season, dict) else []


def episode_of(
    show: Mapping[str, object], season: int, number: int
) -> dict[str, object] | None:
    """Episode `number` of season `season`, or None."""
    for episode in episodes_of(show, season):
        if whole_number(episode.get("episode_number")) == number:
            return episode
    return None


def _series_name(show: Mapping[str, object]) -> str:
    return string_or_none(show.get("name")) or ""


def _season_title(show: Mapping[str, object], season: Mapping[str, object]) -> str:
    own = string_or_none(season.get("name"))
    title = own or f"Season {whole_number(season.get('season_number'))}"
    return f"{_series_name(show)}: {title}"


def _season_url(series: int, season: int) -> str:
    return f"{SITE}/tv/{series}/season/{season}"


def season_candidate(
    show: Mapping[str, object], season: Mapping[str, object]
) -> Candidate | None:
    """One season, or None when it or its series has no number."""
    series = whole_number(show.get("id"))
    number = whole_number(season.get("season_number"))
    if not series or number is None or number < 0:
        return None
    year = year_of(season.get("air_date"))
    episodes = whole_number(season.get("episode_count"))
    facts = [str(year) if year else None, f"{episodes} episodes" if episodes else None]
    lines = (
        " · ".join(f for f in facts if f) or None,
        shorten(season.get("overview")),
    )
    return Candidate(
        external_id=f"{series}-{number}",
        title=_season_title(show, season),
        details=tuple(line for line in lines if line),
        image=picture_ref(season.get("poster_path")),
        url=_season_url(series, number),
    )


def episode_candidate(
    show: Mapping[str, object], episode: Mapping[str, object]
) -> Candidate | None:
    """One episode, or None when it has no numbers or name."""
    series = whole_number(show.get("id"))
    season = whole_number(episode.get("season_number"))
    number = whole_number(episode.get("episode_number"))
    title = string_or_none(episode.get("name"))
    if not series or season is None or not number or title is None:
        return None
    year = year_of(episode.get("air_date"))
    facts = [
        _series_name(show),
        f"S{season:02}E{number:02}",
        str(year) if year else None,
    ]
    lines = (
        " · ".join(f for f in facts if f) or None,
        shorten(episode.get("overview")),
    )
    return Candidate(
        external_id=f"{series}-{season}-{number}",
        title=title,
        details=tuple(line for line in lines if line),
        image=picture_ref(episode.get("still_path")),
        url=f"{_season_url(series, season)}/episode/{number}",
    )


def part_candidates(
    kind: str, show: Mapping[str, object], season: int | None, episode: int | None
) -> list[Candidate]:
    """The series' seasons, or one season's episodes, narrowed to the numbers asked."""
    if kind == "season":
        entries = seasons_of(show) if season is None else [season_of(show, season)]
        found = [season_candidate(show, entry) for entry in entries if entry]
    else:
        number = 1 if season is None else season
        found = [
            episode_candidate(show, entry)
            for entry in episodes_of(show, number)
            if episode is None or whole_number(entry.get("episode_number")) == episode
        ]
    return [candidate for candidate in found if candidate is not None]


def seasons_group(show: Mapping[str, object]) -> RelatedRecords:
    """A series' seasons, listed on its page."""
    found = (season_candidate(show, entry) for entry in seasons_of(show))
    records = tuple(c for c in found if c is not None)
    return RelatedRecords(
        key="seasons",
        label="Seasons",
        kind="season",
        records=records[:_LENGTH],
        total=len(records) if len(records) > _LENGTH else None,
    )


def season_fields(
    show: Mapping[str, object], season: Mapping[str, object]
) -> dict[str, object]:
    """A season's fields, named as other TV is."""
    number = whole_number(season.get("season_number"))
    return {
        "url": _season_url(whole_number(show.get("id")) or 0, number or 0),
        "name": _season_title(show, season),
        "series": _series_name(show),
        "season_number": number,
        "overview": string_or_none(season.get("overview")),
        "air_date": string_or_none(season.get("air_date")),
        "air_year": year_of(season.get("air_date")),
        "number_of_episodes": whole_number(season.get("episode_count")),
        "networks": [
            name
            for network in _objects(show.get("networks"))
            if (name := string_or_none(network.get("name")))
        ],
    }


def episode_fields(
    show: Mapping[str, object], episode: Mapping[str, object]
) -> dict[str, object]:
    """An episode's fields, named as other TV is."""
    series = whole_number(show.get("id")) or 0
    season = whole_number(episode.get("season_number"))
    number = whole_number(episode.get("episode_number"))
    return {
        "url": f"{_season_url(series, season or 0)}/episode/{number}",
        "name": string_or_none(episode.get("name")) or "",
        "series": _series_name(show),
        "season_number": season,
        "episode_number": number,
        "overview": string_or_none(episode.get("overview")),
        "air_date": string_or_none(episode.get("air_date")),
        "air_year": year_of(episode.get("air_date")),
        "runtime": whole_number(episode.get("runtime")) or None,
    }


def part_page(
    record: Candidate, summary: object, groups: list[tuple[str, str, str, list[object]]]
) -> SourceRecord:
    """A season's or episode's page: the record and what it is linked to."""
    related = []
    for key, label, kind, entries in groups:
        records = tuple(e for e in entries if isinstance(e, Candidate))
        if records:
            total = len(records) if len(records) > _LENGTH else None
            shown = records[:_LENGTH]
            related.append(
                RelatedRecords(
                    key=key, label=label, kind=kind, records=shown, total=total
                )
            )
    text = string_or_none(summary)
    return SourceRecord(
        record=without_summary(record, text), summary=text, related=tuple(related)
    )
