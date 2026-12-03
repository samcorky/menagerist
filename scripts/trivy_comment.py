# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Build the pull request comment that sums up the Trivy scans.

``build.yml`` scans the image it built and ``ci.yml`` the lock files and the Dockerfile,
each writing Trivy's JSON report of HIGH and CRITICAL findings. This sorts them the way
the scans decide what fails: a finding with a fix in a package our lock files choose, a
Dockerfile misconfiguration, or a secret in the image blocks the pull request; one in
the base image's own packages is only reported, since its fix is a newer base image
digest that Renovate proposes; and the rest have no fix yet. Every finding is also in
code scanning. A PEP 723 script with no dependencies: ``uv run --script``.
"""

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

MARKER = "<!-- trivy -->"
# Rows shown in each section; the rest are counted.
ROWS = 15


@dataclass(frozen=True)
class Finding:
    """One HIGH or CRITICAL finding, as a table row."""

    where: str
    what: str
    finding: str
    severity: str
    fix: str


def _link(title: str, url: object) -> str:
    return f"[{title}]({url})" if isinstance(url, str) and url else title


def _sort(
    report: dict[str, Any], scanned: str
) -> tuple[list[Finding], list[Finding], list[Finding]]:
    """Split a report into what blocks, what the base image brings, and the unfixed."""
    blocking: list[Finding] = []
    base: list[Finding] = []
    unfixed: list[Finding] = []
    for result in report.get("Results") or []:
        target = str(result.get("Target", ""))
        kind = result.get("Class")
        where = scanned if kind == "lang-pkgs" and scanned == "image" else target
        for vuln in result.get("Vulnerabilities") or []:
            fix = str(vuln.get("FixedVersion") or "")
            found = Finding(
                where=where,
                what=f"{vuln.get('PkgName', '')} {vuln.get('InstalledVersion', '')}",
                finding=_link(
                    str(vuln.get("VulnerabilityID", "")), vuln.get("PrimaryURL")
                ),
                severity=str(vuln.get("Severity", "")),
                fix=fix,
            )
            if not fix:
                unfixed.append(found)
            elif kind == "os-pkgs":
                base.append(found)
            else:
                blocking.append(found)
        for check in result.get("Misconfigurations") or []:
            if check.get("Status") != "FAIL":
                continue
            blocking.append(
                Finding(
                    where=target,
                    what=str(check.get("ID", "")),
                    finding=_link(str(check.get("Title", "")), check.get("PrimaryURL")),
                    severity=str(check.get("Severity", "")),
                    fix="",
                )
            )
        for secret in result.get("Secrets") or []:
            blocking.append(
                Finding(
                    where=target,
                    what=str(secret.get("RuleID", "")),
                    finding=str(secret.get("Title", "")),
                    severity=str(secret.get("Severity", "")),
                    fix="",
                )
            )
    return blocking, base, unfixed


def _table(findings: list[Finding], fix_heading: str) -> list[str]:
    lines = [
        f"| Where | Package or check | Finding | Severity | {fix_heading} |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| {f.where} | {f.what} | {f.finding} | {f.severity} | {f.fix or '-'} |"
        for f in findings[:ROWS]
    ]
    if len(findings) > ROWS:
        lines.append(f"\n…and {len(findings) - ROWS} more, in code scanning.")
    return lines


def _plural(count: int) -> str:
    return f"{count} finding blocks" if count == 1 else f"{count} findings block"


def build_comment(image: dict[str, Any] | None, repository: dict[str, Any]) -> str:
    """Return the comment's Markdown, starting with its marker.

    ``image`` is None when the pull request did not build the image.
    """
    blocking, base, unfixed = _sort(repository, "repository")
    if image is not None:
        more = _sort(image, "image")
        blocking, base, unfixed = (
            more[0] + blocking,
            more[1] + base,
            more[2] + unfixed,
        )
    lines = [MARKER, "### Trivy", ""]
    if image is None:
        lines += [
            "The image was not built for this pull request, so it was not scanned; "
            + "the lock files and the Dockerfile were.",
            "",
        ]
    if not (blocking or base or unfixed):
        lines.append("No HIGH or CRITICAL findings.")
        return "\n".join(lines) + "\n"
    if blocking:
        lines += [f"**{_plural(len(blocking))} this pull request.**", ""]
    else:
        lines += ["**Nothing blocks this pull request.**", ""]
    if blocking:
        lines += ["#### Blocks this pull request", ""]
        lines += _table(blocking, "Fixed in")
        lines += [
            "",
            "Update the package, or add a reviewed exception with an expiry to "
            + "`.trivyignore.yaml`.",
            "",
        ]
    if base:
        lines += ["#### Base image, reported only", ""]
        lines += _table(base, "Fixed in")
        lines += [
            "",
            "Fixed by a newer base image digest, which Renovate proposes once it is "
            + "three days old.",
            "",
        ]
    if unfixed:
        lines += ["#### No fix yet", ""]
        lines += _table(unfixed, "Fixed in")
        lines.append("")
    lines.append("Every finding, at every severity, is in Security > Code scanning.")
    return "\n".join(lines) + "\n"


def _read(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.is_file():
        return None
    report: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return report


def main(argv: list[str] | None = None) -> int:
    """Write the comment for the reports given."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--image", type=Path, help="The image's report, if it was built"
    )
    parser.add_argument("--repository", type=Path, help="The repository's report")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    repository = _read(args.repository) or {"Results": []}
    args.output.write_text(
        build_comment(_read(args.image), repository), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
