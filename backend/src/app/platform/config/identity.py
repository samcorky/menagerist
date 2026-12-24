from functools import lru_cache
from typing import Annotated, ClassVar, Literal

from pydantic import Field, model_validator

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import Cron, Duration, WholeDays, within
from app.platform.config.api import get_api_settings
from app.platform.config.public_origin import public_is_https
from app.platform.units import duration_of


class IdentitySettings(MenageristBaseSettings, group="identity", label="Sign-in"):
    """Configuration for the identity module."""

    retired: ClassVar[dict[str, str]] = {
        "session_ttl_hours": "session_ttl",
        "session_idle_hours": "session_idle",
        "device_ttl_days": "device_ttl",
        "sign_in_window_minutes": "sign_in_window",
        "api_token_default_days": "api_token_default_ttl",
        "api_token_max_days": "api_token_max_ttl",
    }

    session_ttl: Annotated[
        Duration,
        within("1 h"),
        Field(
            description=(
                "Maximum lifetime of a session, even while it is active, written as a "
                + "time such as 7 days. At least 1 h."
            ),
        ),
    ] = "168 h"
    session_idle: Annotated[
        Duration,
        within("0 h"),
        Field(
            description=(
                "Idle timeout, written as a time such as 12 h. 0 h disables this "
                + "limit."
            ),
        ),
    ] = "0 h"
    purge_expired_schedule: Annotated[
        Cron,
        Field(
            title="Sign-in clean-up schedule",
            description=(
                "Cron expression for removing expired sessions, API tokens and devices"
                + " in the instance timezone. Empty disables the job."
            ),
        ),
        Tunable(),
    ] = "15 4 * * *"
    cookie_name: str = Field(
        default="menagerist-session",
        min_length=1,
        pattern=r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$",
        description="Name of the HTTP-only session cookie.",
    )
    device_cookie_name: str = Field(
        default="menagerist-device",
        min_length=1,
        pattern=r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$",
        description=(
            "Name of the HTTP-only cookie that remembers a signed-in browser; it is"
            + " kept on sign-out."
        ),
    )
    device_ttl: Annotated[
        Duration,
        within("1 days"),
        Field(
            description=(
                "How long a browser stays remembered after its last sign-in, for the "
                + "device sign-in limit and the devices list, written as a time such "
                + "as 365 days. At least 1 day."
            ),
        ),
    ] = "365 days"
    cookie_secure: Literal["auto", "origin", "always", "never"] = Field(
        default="auto",
        description=(
            "Secure session cookies: auto detects HTTPS from each request, origin"
            + " follows the scheme of api.public_origin, always and never force it."
        ),
    )
    password_hasher: Literal["scrypt"] = Field(
        default="scrypt",
        description="Password-hashing scheme used for newly created password hashes.",
    )
    sign_in_username_attempts: int = Field(
        default=5,
        ge=1,
        description="Failed sign-ins allowed per username in each throttle window.",
    )
    sign_in_device_attempts: int = Field(
        default=20,
        ge=1,
        description=(
            "Failed sign-ins allowed per window from a remembered browser, counted"
            + " apart from the username's limit so others cannot lock it out."
        ),
    )
    sign_in_ip_attempts: int = Field(
        default=20,
        ge=1,
        description="Failed sign-ins allowed per IP address in each throttle window.",
    )
    api_token_ip_attempts: int = Field(
        default=20,
        ge=1,
        description="Failed API-token checks allowed per IP address per window.",
    )
    sign_in_window: Annotated[
        Duration,
        within("1 min"),
        Field(
            description=(
                "How long the failed sign-in throttle window lasts, written as a time "
                + "such as 15 min. At least 1 min."
            ),
        ),
    ] = "15 min"
    password_hash_concurrency: int = Field(
        default=2,
        ge=1,
        description=(
            "Maximum number of simultaneous password-hash operations in this process."
        ),
    )

    api_token_default_ttl: Annotated[
        Duration,
        within("1 days"),
        WholeDays,
        Field(
            description=(
                "Lifetime offered for a new API token, written as a time such as 90 "
                + "days. At least 1 day."
            ),
        ),
    ] = "90 days"
    api_token_max_ttl: Annotated[
        Duration,
        within("1 days"),
        WholeDays,
        Field(
            description=(
                "Longest lifetime an API token may be given, written as a time such "
                + "as 365 days. At least 1 day."
            ),
        ),
    ] = "365 days"
    api_tokens_per_user: int = Field(
        default=20,
        ge=1,
        description="Most active API tokens one person may hold.",
    )

    @model_validator(mode="after")
    def _check_related_fields(self) -> IdentitySettings:
        default = duration_of(self.api_token_default_ttl)
        if default > duration_of(self.api_token_max_ttl):
            msg = "api_token_default_ttl must not exceed api_token_max_ttl"
            raise ValueError(msg)
        if self.device_cookie_name == self.cookie_name:
            msg = "device_cookie_name must differ from cookie_name"
            raise ValueError(msg)
        return self


@lru_cache(maxsize=1)
def get_identity_settings() -> IdentitySettings:
    """Return the cached identity settings.

    `cookie_secure = origin` is resolved here to `always` or `never` from the scheme
    of `api.public_origin`, so the cookie code only sees the three plain modes.

    Raises:
        ValueError: If `origin` is chosen but no public origin is set.
    """
    settings = IdentitySettings()
    if settings.cookie_secure != "origin":
        return settings
    https = public_is_https(get_api_settings())
    if https is None:
        msg = "COOKIE_SECURE=origin needs MENAGERIST_API_PUBLIC_ORIGIN to be set"
        raise ValueError(msg)
    return settings.model_copy(update={"cookie_secure": "always" if https else "never"})
