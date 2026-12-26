from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class ViewWarning:
    """A part of a view's filter that no longer applies, such as a removed field."""

    path: str
    message: str
