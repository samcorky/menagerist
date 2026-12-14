"""A TVmaze series' seasons and episodes, as records of their own."""

from typing import TYPE_CHECKING, Final

from app.modules.enrichment.adapters.providers._tvmaze_reply import (
    SITE,
    as_object,
    embedded,
    group,
    named,
    network,
    page_url,
    picture_ref,
    plain,
)
from app.modules.enrichment.adapters.providers._values import (
    shorten,
    string_or_none,
    whole_number,
    without_summary,
    year_of,
)
from app.modules.enrichment.domain.provider import Candidate, SourceRecord
from app.modules.enrichment.domain.record_identifiers import identifiers

if TYPE_CHECKING:
    from collections.abc import Mapping

    from app.modules.enrichment.domain.provider import RelatedRecords
    from app.modules.enrichment.domain.series_parts import SeriesPart

# A daily show's season runs to hundreds; a page lists this many.
_LENGTH: Final = 500


def _own_page(body: Mapping[str, object], otherwise: str) -> str:
    """The record's page, only if it is on TVmaze's own site."""
    address = string_or_none(body.get("url"))
    return address if address and address.startswith(f"{SITE}/") else otherwise


def _series_name(show: Mapping[str, object]) -> str:
    return string_or_none(show.get("name")) or ""


def _season_title(show: Mapping[str, object], season: Mapping[str, object]) -> str:
    own = string_or_none(season.get("name"))
    title = own or f"Season {whole_number(season.get('number'))}"
    return f"{_series_name(show)}: {title}"


def season_candidate(
    show: Mapping[str, object], season: Mapping[str, object]
) -> Candidate | None:
    """One season, or None when it or its series has no number."""
    series = whole_number(show.get("id"))
    number = whole_number(season.get("number"))
    if not series or not number:
        return None
    year = year_of(season.get("premiereDate"))
    episodes = whole_number(season.get("episodeOrder"))
    facts = [str(year) if year else None, f"{episodes} episodes" if episodes else None]
    lines = (
        " · ".join(f for f in facts if f) or None,
        shorten(plain(season.get("summary"))),
    )
    return Candidate(
        external_id=f"{series}-{number}",
        title=_season_title(show, season),
        details=tuple(line for line in lines if line),
        image=picture_ref(season.get("image")),
        url=_own_page(season, page_url("tv", series)),
    )


def episode_candidate(
    show: Mapping[str, object], episode: Mapping[str, object]
) -> Candidate | None:
    """One episode, or None when it has no number or name."""
    own = whole_number(episode.get("id"))
    title = string_or_none(episode.get("name"))
    if not own or title is None:
        return None
    season = whole_number(episode.get("season"))
    number = whole_number(episode.get("number"))
    year = year_of(episode.get("airdate"))
    facts = [
        _series_name(show),
        f"S{season:02}E{number:02}" if season and number else None,
        str(year) if year else None,
    ]
    lines = (
        " · ".join(f for f in facts if f) or None,
        shorten(plain(episode.get("summary"))),
    )
    return Candidate(
        external_id=str(own),
        title=title,
        details=tuple(line for line in lines if line),
        image=picture_ref(episode.get("image")),
        url=_own_page(episode, f"{SITE}/episodes/{own}"),
        identifiers=identifiers([("tvmazeepisode", str(own))]),
    )


def part_candidates(
    kind: str, show: Mapping[str, object], wanted: SeriesPart | None
) -> list[Candidate]:
    """The seasons or episodes embedded in `show`, narrowed to the numbers asked."""
    found = []
    for entry in embedded(show, f"{kind}s"):
        season = entry.get("number" if kind == "season" else "season")
        if wanted and whole_number(season) != wanted.season:
            continue
        if (
            kind == "episode"
            and wanted
            and wanted.episode is not None
            and whole_number(entry.get("number")) != wanted.episode
        ):
            continue
        make = season_candidate if kind == "season" else episode_candidate
        candidate = make(show, entry)
        if candidate is not None:
            found.append(candidate)
    return found


def seasons_group(show: Mapping[str, object]) -> RelatedRecords:
    """A series' seasons, listed on its page."""
    records = [season_candidate(show, entry) for entry in embedded(show, "seasons")]
    return group("seasons", "Seasons", "season", records, length=_LENGTH, counted=True)


def season_fields(
    show: Mapping[str, object], season: Mapping[str, object]
) -> dict[str, object]:
    """A season's fields, named as other TV is."""
    shown_on = network(season) or network(show)
    return {
        "url": _own_page(season, page_url("tv", whole_number(show.get("id")))),
        "name": _season_title(show, season),
        "series": _series_name(show),
        "season_number": whole_number(season.get("number")),
        "overview": plain(season.get("summary")),
        "air_date": string_or_none(season.get("premiereDate")),
        "air_year": year_of(season.get("premiereDate")),
        "last_air_date": string_or_none(season.get("endDate")),
        "number_of_episodes": whole_number(season.get("episodeOrder")),
        "networks": [name] if (name := named(shown_on)) else [],
    }


def episode_show(episode: Mapping[str, object]) -> dict[str, object]:
    """The series embedded in an episode."""
    return as_object(as_object(episode.get("_embedded")).get("show"))


def episode_fields(episode: Mapping[str, object]) -> dict[str, object]:
    """An episode's fields, named as other TV is."""
    show = episode_show(episode)
    own = whole_number(episode.get("id"))
    return {
        "url": _own_page(episode, f"{SITE}/episodes/{own}"),
        "name": string_or_none(episode.get("name")) or "",
        "series": _series_name(show),
        "season_number": whole_number(episode.get("season")),
        "episode_number": whole_number(episode.get("number")),
        "overview": plain(episode.get("summary")),
        "air_date": string_or_none(episode.get("airdate")),
        "air_year": year_of(episode.get("airdate")),
        "runtime": whole_number(episode.get("runtime")),
    }


def season_page(
    show: Mapping[str, object],
    season: Mapping[str, object],
    series: Candidate | None,
) -> SourceRecord:
    """A season with its series and episodes."""
    number = whole_number(season.get("number"))
    episodes = [
        episode_candidate(show, entry)
        for entry in embedded(show, "episodes")
        if whole_number(entry.get("season")) == number
    ]
    groups = [
        group("series", "Series", "tv", [series], length=1),
        group(
            "episodes",
            "Episodes",
            "episode",
            episodes,
            length=_LENGTH,
            counted=True,
        ),
    ]
    found = season_candidate(show, season)
    assert found is not None
    summary = plain(season.get("summary"))
    return SourceRecord(
        record=without_summary(found, summary),
        summary=summary,
        related=tuple(g for g in groups if g.records),
    )


def episode_page(
    episode: Mapping[str, object], series: Candidate | None
) -> SourceRecord:
    """An episode with its series and season."""
    show = episode_show(episode)
    number = whole_number(episode.get("season"))
    season = season_candidate(show, {"number": number})
    groups = [
        group("series", "Series", "tv", [series], length=1),
        group("season", "Season", "season", [season], length=1),
    ]
    found = episode_candidate(show, episode)
    assert found is not None
    summary = plain(episode.get("summary"))
    return SourceRecord(
        record=without_summary(found, summary),
        summary=summary,
        related=tuple(g for g in groups if g.records),
    )
