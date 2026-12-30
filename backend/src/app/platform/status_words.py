"""How a readiness check reads: its group, its name and its value with the unit.

The words the status page uses (`formatGroup`, `formatLabel`, `formatObservedValue`),
for `menagerist status`; both sides are tested against
`shared/contracts/status-checks.json`.
"""

import re

from app.platform.cli_output import format_bytes

_STATES = {
    "not-writable": "Not writable",
    "missing": "Missing",
    "writable": "Writable",
    "running": "Running",
    "stale": "No recent heartbeat",
    "unknown": "Unknown",
}

_SOURCES = {
    "on": "On, not used yet",
    "no-key": "No API key set",
    "answering": "Answering",
    "unreachable": "Last lookup: could not reach it",
    "timeout": "Last lookup: timed out",
    "rate-limited": "Last lookup: asked to slow down",
    "paused": "Waiting, as it asked",
    "unreadable": "Last lookup: reply could not be read",
    "key-missing": "No API key set",
    "key-rejected": "Last lookup: API key not accepted",
}

_NAMES = {
    "Tmdb": "TMDB",
    "Musicbrainz": "MusicBrainz",
    "Viaf": "VIAF",
    "Digikey": "DigiKey",
}


def format_group(key: str) -> str:
    """`database` -> `Database`; the sources read as "Enrichment sources"."""
    return "Enrichment sources" if key == "sources" else key[:1].upper() + key[1:]


def format_label(camel: str) -> str:
    """`proxyInsecureOrigin` -> `Proxy Insecure Origin`, with CORS, HTTPS and names."""
    spaced = re.sub(r"([A-Z])", r" \1", camel)
    label = spaced[:1].upper() + spaced[1:]
    label = re.sub(r"\bCors\b", "CORS", label)
    label = _NAMES.get(label, label)
    return re.sub(r"\bHttps?\b", lambda word: word.group(0).upper(), label)


def _counted(value: object, one: str, many: str, zero: str) -> str:
    if value == 0:
        return zero
    return f"{value} {one if value == 1 else many}"


def format_observed_value(value: object, unit: str | None) -> str:  # noqa: C901
    """A check's value with its unit, as the status page shows it."""
    if value == "unknown":
        return "Unknown"
    is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
    match unit:
        case "percent":
            return f"{_number(value)}%"
        case "ms":
            return f"{_number(value)} ms"
        case "GiB" if is_number:
            return f"{float(value):.2f} GiB"  # type: ignore[arg-type]
        case "bytes" if is_number:
            return format_bytes(value)  # type: ignore[arg-type]
        case "state" if isinstance(value, str) and value in _STATES:
            return _STATES[value]
        case "source" if isinstance(value, str) and value in _SOURCES:
            return _SOURCES[value]
        case "open origins":
            return "Listed origins only" if value == 0 else "Any origin allowed"
        case "flagged requests":
            if value == 0:
                return "Nothing unusual in the last hour"
            noun = "request" if value == 1 else "requests"
            return f"{value} flagged {noun} in the last hour"
        case "proxy":
            return "Not used" if value is None else f"Through {value}"
        case "jobs":
            return _counted(value, "job", "jobs", "None")
        case "warnings":
            return _counted(value, "warning", "warnings", "None")
        case "locked":
            return "None locked" if value == 0 else f"{value} locked"
        case "runs":
            return "None waiting" if value == 0 else f"{value} waiting"
        case "exempt hosts":
            if value == 0:
                return "No exemptions"
            return (
                f"{value} {'entry skips' if value == 1 else 'entries skip'} the proxy"
            )
    return _number(value)


def _number(value: object) -> str:
    """A number as JavaScript's `String()` writes it: no `.0` on a whole float."""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)
