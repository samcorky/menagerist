"""Make the lock file of every script in ``scripts/`` that carries inline metadata.

CI refuses such a script without a lock file beside it (``UV_LOCKED``), so run this
after changing a script's dependencies or the pinned uv. ``--check`` changes nothing and
fails if a lock file is missing or out of date.
"""

import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MARKER = "# /// script"


def inline_scripts() -> list[Path]:
    """Return the scripts that start their inline metadata block, in name order."""
    return sorted(
        path
        for path in SCRIPTS.glob("*.py")
        if any(line.rstrip() == MARKER for line in path.read_text("utf-8").splitlines())
    )


def main(argv: list[str]) -> int:
    """Lock each script, or only check them, and return the exit code."""
    check = "--check" in argv
    failed = 0
    for path in inline_scripts():
        command = ["uv", "lock", "--script", str(path)]
        if check:
            command.append("--check")
        if subprocess.run(command, check=False).returncode != 0:
            print(f"Not locked: {path.name}", file=sys.stderr)
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
