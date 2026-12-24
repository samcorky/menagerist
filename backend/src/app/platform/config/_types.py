"""Validated setting value types; each is kept as the string the consumer needs."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import TYPE_CHECKING, Annotated, Any, Literal
from zoneinfo import available_timezones

from cronsim import CronSim, CronSimError
from pydantic import (
    AfterValidator,
    AnyHttpUrl,
    BeforeValidator,
    GetCoreSchemaHandler,
    GetJsonSchemaHandler,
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

if TYPE_CHECKING:
    from pydantic.json_schema import JsonSchemaValue
    from pydantic_core import CoreSchema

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


@dataclass(frozen=True, kw_only=True)
class DurationConstraints:
    """Limits for a `Duration`, written as times: `ge`, `le` and `multiple_of`.

    The names follow `Field(ge=, le=, multiple_of=)`, which cannot be used here
    because the value is kept as text. They are read when a value is checked, not when
    the class is defined: the shared units file is not always reachable at import time
    (the image's schema dump). The same limits go into the property's `x-menagerist`
    data, so the generated reference states them.
    """

    ge: str | None = None
    le: str | None = None
    multiple_of: str | None = None

    def __post_init__(self) -> None:
        """Refuse constraints that constrain nothing."""
        if self.ge is None and self.le is None and self.multiple_of is None:
            raise ValueError("DurationConstraints needs at least one limit")

    def check(self, value: str | None) -> str | None:
        """Return `value` when it meets every limit, or raise `ValueError`.

        An unset value (`None`, for a setting that may be left off) has no time to hold
        to a limit.
        """
        if value is None:
            return value
        taken = duration_of(value)
        floor = None if self.ge is None else duration_of(self.ge)
        ceiling = None if self.le is None else duration_of(self.le)
        if (floor is not None and taken < floor) or (
            ceiling is not None and taken > ceiling
        ):
            if self.ge is None:
                span = f"at most {self.le}"
            elif self.le is None:
                span = f"at least {self.ge}"
            else:
                span = f"between {self.ge} and {self.le}"
            raise ValueError(f"must be {span}")
        if self.multiple_of is not None and taken % duration_of(self.multiple_of):
            raise ValueError(f"must be a multiple of {self.multiple_of}")
        return value

    def __get_pydantic_core_schema__(
        self, source: type[Any], handler: GetCoreSchemaHandler
    ) -> CoreSchema:
        """Check the value after the `Duration` type has read it."""
        return AfterValidator(self.check).__get_pydantic_core_schema__(source, handler)

    def __get_pydantic_json_schema__(
        self, schema: CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        """Write the limits to the property's `x-menagerist` data."""
        json_schema = handler(schema)
        limits = {
            "ge": self.ge,
            "le": self.le,
            "multipleOf": self.multiple_of,
        }
        json_schema.setdefault("x-menagerist", {}).update(
            {name: limit for name, limit in limits.items() if limit is not None}
        )
        return json_schema
