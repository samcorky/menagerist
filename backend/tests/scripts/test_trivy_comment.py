"""Tests for scripts/trivy_comment.py: the Trivy pull request comment."""

import importlib.util
import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from types import ModuleType

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "trivy_comment.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("trivy_comment", SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["trivy_comment"] = module
    spec.loader.exec_module(module)
    return module


comment = _load()


def _vuln(
    package: str,
    cve: str,
    *,
    fixed: str = "",
    severity: str = "HIGH",
    installed: str = "1.0",
) -> dict[str, Any]:
    return {
        "VulnerabilityID": cve,
        "PkgName": package,
        "InstalledVersion": installed,
        "FixedVersion": fixed,
        "Status": "fixed" if fixed else "affected",
        "Severity": severity,
        "Title": f"{package}: something bad",
        "PrimaryURL": f"https://avd.aquasec.com/nvd/{cve.lower()}",
    }


IMAGE: dict[str, Any] = {
    "Results": [
        {
            "Target": "menagerist:local (debian 13.7)",
            "Class": "os-pkgs",
            "Vulnerabilities": [
                _vuln("libzstd1", "CVE-2026-124851", fixed="1.5.7+dfsg-1+deb13u1"),
                _vuln("libssl3t64", "CVE-2026-107494"),
            ],
        },
        {
            "Target": "Python",
            "Class": "lang-pkgs",
            "Vulnerabilities": [
                _vuln("starlette", "CVE-2026-1", fixed="1.1", severity="CRITICAL"),
            ],
        },
    ]
}
REPOSITORY: dict[str, Any] = {
    "Results": [
        {
            "Target": "uv.lock",
            "Class": "lang-pkgs",
            "Vulnerabilities": [_vuln("httpx", "CVE-2026-2", fixed="0.29")],
        },
        {
            "Target": "Dockerfile",
            "Class": "config",
            "Misconfigurations": [
                {
                    "ID": "DS-0002",
                    "Title": "Image user should not be 'root'",
                    "Severity": "HIGH",
                    "Status": "FAIL",
                    "PrimaryURL": "https://avd.aquasec.com/misconfig/ds002",
                },
                {
                    "ID": "DS-0026",
                    "Title": "No HEALTHCHECK defined",
                    "Severity": "HIGH",
                    "Status": "PASS",
                },
            ],
        },
    ]
}


def test_the_comment_starts_with_its_marker() -> None:
    """The marker is how a later run finds the comment to update."""
    assert comment.build_comment({"Results": []}, {"Results": []}).startswith(
        comment.MARKER
    )


def test_a_clean_scan_says_so_in_one_line() -> None:
    """Nothing to list: one line, no empty tables."""
    body = comment.build_comment({"Results": []}, {"Results": []})

    assert "No HIGH or CRITICAL findings" in body
    assert "|" not in body


def test_fixable_findings_in_locked_packages_and_the_dockerfile_block() -> None:
    """What our lock files and Dockerfile choose, with a fix, is what fails."""
    body = comment.build_comment(IMAGE, REPOSITORY)
    blocking = body.split("#### Blocks this pull request")[1].split("####")[0]

    assert "3 findings block this pull request" in body
    assert "starlette" in blocking
    assert "CVE-2026-1" in blocking
    assert "1.1" in blocking
    assert "httpx" in blocking
    assert "Image user should not be 'root'" in blocking
    assert "libzstd1" not in blocking


def test_a_base_image_finding_with_a_fix_is_reported_as_renovate_s() -> None:
    """Its fix is a newer base image digest, so it is listed apart and never blocks."""
    body = comment.build_comment(IMAGE, {"Results": []})
    base = body.split("#### Base image, reported only")[1].split("####")[0]

    assert "libzstd1" in base
    assert "1.5.7+dfsg-1+deb13u1" in base
    assert "Renovate" in base


def test_a_finding_with_no_fix_is_listed_apart() -> None:
    """Nothing to do yet but watch it."""
    body = comment.build_comment(IMAGE, {"Results": []})
    unfixed = body.split("#### No fix yet")[1]

    assert "libssl3t64" in unfixed
    assert "CVE-2026-107494" in unfixed


def test_a_passing_check_is_not_a_finding() -> None:
    """Trivy lists checks that passed too; only failures are findings."""
    assert "HEALTHCHECK" not in comment.build_comment({"Results": []}, REPOSITORY)


def test_an_image_that_was_not_built_says_it_was_not_scanned() -> None:
    """A pull request that does not touch the image skips the build."""
    body = comment.build_comment(None, {"Results": []})

    assert "image was not built" in body


def test_a_secret_in_the_image_is_listed_and_blocks() -> None:
    """A secret baked into the image is never acceptable."""
    image = {
        "Results": [
            {
                "Target": "app/config.py",
                "Class": "secret",
                "Secrets": [
                    {"RuleID": "github-pat", "Title": "GitHub PAT", "Severity": "HIGH"}
                ],
            }
        ]
    }

    body = comment.build_comment(image, {"Results": []})

    assert "1 finding blocks this pull request" in body
    assert "GitHub PAT" in body
    assert "app/config.py" in body


def test_a_long_section_is_cut_short_with_a_count() -> None:
    """A rebuilt base image can bring dozens; the comment stays readable."""
    many = {
        "Results": [
            {
                "Target": "menagerist:local (debian 13.7)",
                "Class": "os-pkgs",
                "Vulnerabilities": [
                    _vuln(f"lib{n}", f"CVE-2026-{n}", fixed="2") for n in range(30)
                ],
            }
        ]
    }

    body = comment.build_comment(many, {"Results": []})

    assert "lib0" in body
    assert f"and {30 - comment.ROWS} more" in body


def test_main_reads_the_files_and_writes_the_comment(tmp_path: Path) -> None:
    """A missing image report means the image was not scanned."""
    repository = tmp_path / "repository.json"
    repository.write_text(json.dumps(REPOSITORY), encoding="utf-8")
    output = tmp_path / "comment.md"

    code = comment.main(
        [
            "--image",
            str(tmp_path / "missing.json"),
            "--repository",
            str(repository),
            "--output",
            str(output),
        ]
    )

    assert code == 0
    body = output.read_text(encoding="utf-8")
    assert "image was not built" in body
    assert "httpx" in body


def test_main_needs_an_output(capsys: pytest.CaptureFixture[str]) -> None:
    """The arguments are checked, as every comment script does."""
    with pytest.raises(SystemExit) as stop:
        comment.main([])
    assert stop.value.code == 2
    assert "--output" in capsys.readouterr().err
