"""Validated setting value types; each is kept as the string the consumer needs."""

from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Annotated, Literal
from zoneinfo import available_timezones

from cronsim import CronSim, CronSimError
from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BeforeValidator,
    IPvAnyAddress,
    IPvAnyNetwork,
    ValidateAs,
)
from pydantic_settings import NoDecode

from app.platform.config._markers import UIMeta
from app.platform.units import (
    DATA_SIZE,
    DURATION,
    data_size_bytes,
    duration_of,
    normalise_data_size,
    normalise_duration,
)

_DEFAULT_PORTS = {"http": 80, "https": 443}


def _split_csv(v: object) -> list[str] | object:
    if isinstance(v, str):
        return [item.strip() for item in v.split(",") if item.strip()]
    return v


def _star_alone[T](items: list[T]) -> list[T]:
    if "*" in items and len(items) > 1:
        raise ValueError('"*" cannot be combined with other entries')
    return items


type CSV[T] = Annotated[list[T], NoDecode, BeforeValidator(_split_csv)]
# A CSV that may instead be the single entry "*" (any).
type StarOrCSV[T] = Annotated[
    list[Literal["*"] | T],
    NoDecode,
    BeforeValidator(_split_csv),
    AfterValidator(_star_alone),
]


def _origin(value: object) -> str:
    """Return `scheme://host[:port]` as browsers send it; reject anything more."""
    url = AnyHttpUrl(str(value))
    if url.path not in (None, "", "/") or url.query or url.fragment or url.username:
        raise ValueError("an origin is scheme://host[:port] with no path or query")
    port = "" if url.port == _DEFAULT_PORTS[url.scheme] else f":{url.port}"
    return f"{url.scheme}://{url.host}{port}"


type Origin = Annotated[str, ValidateAs(AnyHttpUrl, _origin)]
type ProxyAddress = Annotated[str, ValidateAs(IPvAnyAddress | IPvAnyNetwork, str)]


def _cron(value: str) -> str:
    """Accept a five-part cron expression; empty means the job is off.

    The scheduler evaluates exactly five parts, so the seconds-first six-part form that
    `cronsim` also reads is refused here rather than failing on the worker.
    """
    if value:
        if len(value.split()) != 5:
            msg = f"invalid cron schedule: {value} (a schedule has five parts)"
            raise ValueError(msg)
        try:
            CronSim(value, datetime(2000, 1, 1, tzinfo=UTC))
        except CronSimError as exc:
            msg = f"invalid cron schedule: {value}"
            raise ValueError(msg) from exc
    return value


type Cron = Annotated[str, ValidateAs(str, _cron), UIMeta(kind="cron")]

# The value that leaves the zone to the browser.
BROWSER_ZONE = "browser"


@cache
def _zones() -> frozenset[str]:
    return frozenset(available_timezones())


def _time_zone(value: str) -> str:
    """Accept `browser` or an IANA zone name such as `Europe/London`."""
    if value != BROWSER_ZONE and value not in _zones():
        msg = f"unknown time zone: {value} (use an IANA name such as Europe/London)"
        raise ValueError(msg)
    return value


type TimeZoneChoice = Annotated[
    str, ValidateAs(str, _time_zone), UIMeta(kind="timezone")
]


def _data_size(value: str) -> str:
    """Accept a number and a unit, such as `2 GiB`; `0 B` is a limit that is off."""
    return normalise_data_size(value)


# A size, kept as text with its unit: read it in bytes with `data_size_bytes`.
type DataSize = Annotated[
    str, ValidateAs(str, _data_size), UIMeta(kind="units", units=DATA_SIZE)
]


def _byte_limit(value: object) -> object:
    """Read `100 MiB` as bytes; a bare number stays the byte count it always was."""
    if isinstance(value, str):
        try:
            return data_size_bytes(value)
        except ValueError:
            pass  # not a size: pydantic reads it as a byte count, as it always did
    return value


# A size limit kept in bytes, written as `100 MiB` or as a plain byte count.
ByteLimit = Annotated[int, BeforeValidator(_byte_limit), UIMeta(unit="bytes")]


_LONGEST = timedelta(days=36500)


def _duration(value: str) -> str:
    """Accept a number and a unit, such as `2 days` or `12 h`, up to 100 years."""
    text = normalise_duration(value)
    if duration_of(text) > _LONGEST:
        raise ValueError("must be no more than 36500 days")
    return text


# A time, kept as text with its unit: read it with `duration_of`.
type Duration = Annotated[
    str, ValidateAs(str, _duration), UIMeta(kind="units", units=DURATION)
]


def within(low: str, high: str | None = None) -> AfterValidator:
    """Limit a `Duration` to `low` and, if given, `high`, each written as a time."""

    def check(value: str) -> str:
        # Read the limits here, not when the class is defined: the shared units file
        # is not always reachable at import time (the image's schema dump).
        floor = duration_of(low)
        ceiling = None if high is None else duration_of(high)
        taken: timedelta = duration_of(value)
        if taken < floor or (ceiling is not None and taken > ceiling):
            span = f"at least {low}" if high is None else f"between {low} and {high}"
            raise ValueError(f"must be {span}")
        return value

    return AfterValidator(check)


def whole_days(value: str) -> str:
    """Refuse a time that is not a whole number of days, such as `36 h`.

    The settings that use it are applied in whole days, so a part of a day would be
    dropped without a word.
    """
    if duration_of(value) % timedelta(days=1):
        raise ValueError("must be a whole number of days")
    return value


# Add it after `within`, for a time that is applied in whole days.
WholeDays = AfterValidator(whole_days)
