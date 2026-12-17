"""tools/cut_version.py: cutting a version sets it and dates its changelog, or stops before changing anything.

`make version V=X.Y.Z` runs it, then the gates (docs/RELEASING.md, "Versions").
"""

from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path

import cut_version
import pytest

TODAY = date(2026, 12, 18)
PENDING = "# Changelog\n\n## Unreleased\n\n- A change.\n\n## 0.2.0 - 2026-10-05\n\n- Before.\n"


def git(repo: Path, *args: str) -> None:
    identity = ["-c", "user.name=Example", "-c", "user.email=example@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", *identity, *args], cwd=repo, check=True, capture_output=True, text=True)


def project(root: Path, changelog: str = PENDING, version: str = "0.2.0") -> Path:
    """A committed repo laid out as this one is, holding only what cutting a version reads."""
    (root / "src" / "leadline").mkdir(parents=True)
    (root / "src" / "leadline" / "__init__.py").write_text(
        f'"""leadline."""\n\n__version__ = "{version}"\n', encoding="utf-8"
    )
    (root / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-q", "-m", "start")
    return root


def files(root: Path) -> tuple[str, str]:
    return (
        (root / "src" / "leadline" / "__init__.py").read_text(encoding="utf-8"),
        (root / "CHANGELOG.md").read_text(encoding="utf-8"),
    )


def test_a_version_is_set_and_its_unreleased_changes_dated(tmp_path: Path) -> None:
    root = project(tmp_path)

    assert cut_version.cut("0.2.1", root, TODAY) == []
    source, changelog = files(root)
    assert '__version__ = "0.2.1"' in source
    assert changelog == (
        "# Changelog\n\n## Unreleased\n\n## 0.2.1 - 2026-12-18\n\n- A change.\n\n## 0.2.0 - 2026-10-05\n\n- Before.\n"
    ), "a fresh, empty Unreleased heading for the next changes"


PROBLEMS = {
    "not_x_y_z": ("0.2", PENDING, "version 0.2 is not X.Y.Z"),
    "not_newer": ("0.2.0", PENDING, "version 0.2.0 is not newer than 0.2.0"),
    "older": ("0.1.9", PENDING, "version 0.1.9 is not newer than 0.2.0"),
    "no_unreleased": (
        "0.2.1",
        "# Changelog\n\n## 0.2.0 - 2026-10-05\n",
        "CHANGELOG.md has no `## Unreleased` changes: write them there first",
    ),
    "empty_unreleased": (
        "0.2.1",
        "# Changelog\n\n## Unreleased\n\n## 0.2.0 - 2026-10-05\n",
        "CHANGELOG.md has no `## Unreleased` changes: write them there first",
    ),
}


@pytest.mark.parametrize(("version", "changelog", "problem"), PROBLEMS.values(), ids=PROBLEMS.keys())
def test_a_problem_is_named_and_nothing_changes(tmp_path: Path, version: str, changelog: str, problem: str) -> None:
    root = project(tmp_path, changelog)
    before = files(root)

    assert cut_version.cut(version, root, TODAY) == [problem]
    assert files(root) == before


def test_uncommitted_changes_stop_it(tmp_path: Path) -> None:
    root = project(tmp_path)
    (root / "notes.txt").write_text("x", encoding="utf-8")
    before = files(root)

    assert cut_version.cut("0.2.1", root, TODAY) == ["the work tree has uncommitted changes: commit them first"]
    assert files(root) == before


def test_the_command_exits_1_naming_each_problem_or_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = project(tmp_path)

    assert cut_version.main(["0.2"], root) == 1
    assert "version 0.2 is not X.Y.Z" in capsys.readouterr().err
    assert cut_version.main(["0.2.1"], root) == 0
