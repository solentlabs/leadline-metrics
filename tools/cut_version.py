"""Cut a version: set `__version__` and date CHANGELOG.md's `## Unreleased` changes under a fresh, empty
`## Unreleased`, or stop before changing anything, naming each problem.

`make version V=X.Y.Z` runs it, then `make setup`, the gates and tools/check_release.py (docs/RELEASING.md,
"Versions"). It never commits, tags or pushes: the version commit is the maintainer's to review.

    python tools/cut_version.py X.Y.Z    # exit 0, or 1 naming each problem
"""

from __future__ import annotations

import re
import subprocess
import sys
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = "src/leadline/__init__.py"
_VERSION = re.compile(r'^__version__ = "([^"]+)"$', re.MULTILINE)
_UNRELEASED = re.compile(r"^## Unreleased\n(.*?)(?=^## |\Z)", re.MULTILINE | re.DOTALL)
_X_Y_Z = re.compile(r"\d+\.\d+\.\d+")


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def _dirty(root: Path) -> bool:
    # git from the PATH, with fixed arguments.
    done = subprocess.run(
        ["git", "status", "--porcelain"],  # noqa: S607
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return bool(done.stdout.strip())


def cut(version: str, root: Path = ROOT, today: date | None = None) -> list[str]:
    """Set `version` and date the unreleased changes in `root`; the problems that stop it, changing nothing."""
    source_path, changelog_path = root / VERSION_FILE, root / "CHANGELOG.md"
    source = source_path.read_text(encoding="utf-8")
    changelog = changelog_path.read_text(encoding="utf-8")
    match = _VERSION.search(source)
    current = match.group(1) if match else None
    found = []
    if not _X_Y_Z.fullmatch(version):
        found.append(f"version {version} is not X.Y.Z")
    elif current and _X_Y_Z.fullmatch(current) and _numbers(version) <= _numbers(current):
        found.append(f"version {version} is not newer than {current}")
    unreleased = _UNRELEASED.search(changelog)
    if not unreleased or not unreleased.group(1).strip():
        found.append("CHANGELOG.md has no `## Unreleased` changes: write them there first")
    if _dirty(root):
        found.append("the work tree has uncommitted changes: commit them first")
    if found:
        return found
    day = (today or datetime.now(timezone.utc).astimezone().date()).isoformat()  # the local day
    source_path.write_text(_VERSION.sub(f'__version__ = "{version}"', source, count=1), encoding="utf-8")
    dated = changelog.replace("## Unreleased\n", f"## Unreleased\n\n## {version} - {day}\n", 1)
    changelog_path.write_text(dated, encoding="utf-8")
    return []


def main(argv: list[str], root: Path = ROOT) -> int:
    found = cut(argv[0], root) if len(argv) == 1 else ["usage: python tools/cut_version.py X.Y.Z"]
    for problem in found:
        sys.stderr.write(f"{problem}\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
