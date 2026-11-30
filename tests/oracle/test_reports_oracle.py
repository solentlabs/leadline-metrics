"""The maintainer's reports, as config, give what the script's report writers give (ADR: reports are config-driven
marked blocks).

Marked oracle: it needs the real script, the real metrics folder beside it, and the maintainer's leadline config
(the `leadline_config` local setting), whose `reports` it runs. Both sides work on copies; the real folder is
only read. The script runs its freshness check and its report writers on a copy of the real row files, through
the oracle harness; leadline's engine then runs the config on a copy of what the script left, so both read the
same rows, the health row included.

The script writes two report files: its tables file (the page its LEGACY_FILE line names), whose tables it
rewrites in place, and SCRIPT_LINES, which it rewrites whole. The config must have a file of the tables file's
name. Each report file starts from the real one without its lines blocks and with any marker lines taken out, so
the test holds whether or not the files carry markers; for leadline, markers then go around the tables its table
blocks name (found by their header line), as its first write would find them. The script's side starts with the
tables file only, since nothing reads SCRIPT_LINES back. Then:

- the tables file, without its lines blocks and marker lines, is the script's, byte for byte but for blank lines at
  its ends (where new lines blocks went): the tables match and nothing outside them is lost;
- the config's lines blocks with something to show, in config order across its files, hold every line of the
  script's SCRIPT_LINES, in the script's order. Lines leadline adds between them pass: the script is frozen, so a
  summary of a project it never knew has no counterpart, and the summary grows as leadline collects more.

Other files, and their table blocks, are leadline's own reports, which the script has nothing to match. In the
lines only the differences in DECIDED may remain, lines that match one of its patterns left out on both sides, and
the script's headings over nothing (EMPTY_SECTION).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

import local_settings
import pytest
import script_harness
from row_files import file_at

from leadline import reports, store
from leadline.context import Context
from leadline.http import Http

pytestmark = pytest.mark.oracle

CALLS = ["check_freshness", "update_legacy_table", "update_support_table", "update_trends_file"]
# The file the script's lines writer rewrites whole, relative to the metrics folder.
SCRIPT_LINES = "../TRENDS.md"

# The differences a decision calls for, each a pattern for the lines it touches and the decision.
DECIDED = {
    r"^- Stale: ": "stale is health's term, where each source says whether it lags (ARCHITECTURE, 'Terms')",
    r"^- (?:Script|leadline) ": "the version line names what generated the page, leadline or the script",
    r"^# ": "a page's title is the config's: the script titled its one lines file, a config titles each of its pages",
}
# A block with nothing to show is only its markers (ADR: reports are config-driven marked blocks), where the
# script writes some sections' headings over nothing.
EMPTY_SECTION = re.compile(r"\n## [^\n]*\n\n(?=\n## |\Z)")


def _decided(text: str) -> list[str]:
    # Blank lines at the ends are left out after the decided lines are: the script starts the file with a blank line
    # when nothing is critical, and one follows its title, where leadline writes none.
    kept = (line for line in EMPTY_SECTION.sub("", text).splitlines() if not any(re.search(p, line) for p in DECIDED))
    return "\n".join(kept).strip("\n").splitlines()


def _missing(expected: Sequence[str], actual: Sequence[str]) -> list[str]:
    """The lines of `expected` that `actual` doesn't hold in order: from the first it lacks, the rest."""
    rest = iter(actual)
    for i, line in enumerate(expected):
        if line not in rest:
            return list(expected[i:])
    return []


def _config() -> list[dict[str, Any]]:
    loaded = json.loads(local_settings.path("leadline_config").read_text(encoding="utf-8"))
    cfg: list[dict[str, Any]] = loaded["reports"]
    assert reports.validate(cfg) == []
    return cfg


def _by_file(cfg: Sequence[Mapping[str, Any]]) -> dict[str, list[Mapping[str, Any]]]:
    files: dict[str, list[Mapping[str, Any]]] = {}
    for entry in cfg:
        files.setdefault(entry["file"], []).append(entry)
    return files


def _now(metrics: Path) -> str:
    """The run's frozen time: late on the newest date any row file holds, as the nightly run is."""
    newest = max(
        (day for path in metrics.glob("*.jsonl") for day in store.rows_by_date(file_at(path)) if store.parse_date(day)),
    )
    return f"{newest}T23:45:00"


def _header(table: Mapping[str, Any]) -> str:
    return "| " + " | ".join(column["title"] for column in table["columns"]) + " |"


def _marked(text: str, entries: Sequence[Mapping[str, Any]]) -> str:
    """`text` with each table block's markers around the table whose header line it writes."""
    lines = text.splitlines(keepends=True)
    for entry in entries:
        start = next(i for i, line in enumerate(lines) if line.strip() == _header(entry["table"]))
        end = start
        while end < len(lines) and lines[end].strip().startswith("|"):
            end += 1
        name = entry["block"]
        lines[start:end] = [f"<!-- leadline:start {name} -->\n", *lines[start:end], f"<!-- leadline:end {name} -->\n"]
    return "".join(lines)


def _tables_file(script: Path) -> str:
    """The script's tables file, relative to the metrics folder, from the one line that names it."""
    found = re.search(r'^LEGACY_FILE="\$\{BASE_DIR\}/([^"/]+)"$', script.read_text(encoding="utf-8"), re.M)
    assert found, "the script names no tables file"
    return f"../{found.group(1)}"


def _block(text: str, name: str) -> str:
    """The text of block `name` in `text`, markers left out; "" where it has none."""
    found = re.search(
        rf"^<!-- leadline:start {re.escape(name)} -->\n(.*?)^<!-- leadline:end {re.escape(name)} -->\n",
        text,
        re.M | re.S,
    )
    return found.group(1) if found else ""


def _without(text: str, names: Sequence[str]) -> str:
    """`text` without the blocks `names`, markers and text both."""
    for name in names:
        text = re.sub(
            rf"^<!-- leadline:start {re.escape(name)} -->\n.*?^<!-- leadline:end {re.escape(name)} -->\n",
            "",
            text,
            flags=re.M | re.S,
        )
    return text


def _unmarked(text: str) -> str:
    return re.sub(r"^<!-- leadline:(?:start|end) \S+ -->\n", "", text, flags=re.M)


def test_the_reports_config_gives_the_scripts_reports(tmp_path: Path) -> None:
    script = script_harness.script_path()
    real = script.parent / "metrics"
    cfg = _config()
    files = _by_file(cfg)
    tables_file = _tables_file(script)
    assert tables_file in files, f"the config has no {tables_file}, the script's tables file"
    lines_of = {file: [e["block"] for e in entries if "table" not in e] for file, entries in files.items()}
    start = {
        file: _unmarked(_without((real / file).read_text(encoding="utf-8"), lines_of[file]))
        for file in files
        if (real / file).exists()
    }

    case = tmp_path / "case"
    shutil.copytree(real, case / "seed", ignore=lambda _, names: [n for n in names if not n.endswith(".jsonl")])
    (case / "responses").mkdir()
    (case / "case.json").write_text(json.dumps({"now": _now(case / "seed"), "calls": CALLS}), encoding="utf-8")
    work = tmp_path / "script"
    (work / "community").mkdir(parents=True)
    Path(os.path.normpath(work / "community" / "metrics" / tables_file)).write_text(
        start.get(tables_file, ""), encoding="utf-8"
    )
    done = script_harness.run_script(case, work)
    assert done.returncode == 0, done.output
    assert done.unmatched == []

    out = tmp_path / "leadline" / "community" / "metrics"
    shutil.copytree(done.metrics, out, ignore=lambda _, names: [n for n in names if not n.endswith(".jsonl")])
    for file, text in start.items():
        (out / file).write_text(_marked(text, [e for e in files[file] if "table" in e]), encoding="utf-8")
    ctx = Context(
        now=datetime.now(timezone.utc), out_dir=out, log=logging.getLogger("leadline"), http=Http("oracle/1.0")
    )
    reports.write(ctx, cfg)
    assert ctx.critical == []

    expected = (done.metrics / tables_file).read_text(encoding="utf-8")
    written = _unmarked(_without((out / tables_file).read_text(encoding="utf-8"), lines_of[tables_file]))
    assert written.strip("\n") == expected.strip("\n"), tables_file
    texts = {file: (out / file).read_text(encoding="utf-8") for file in files}
    shown = [_block(texts[e["file"]], e["block"]) for e in cfg if "table" not in e]
    lines = (done.metrics / SCRIPT_LINES).read_text(encoding="utf-8")
    assert _missing(_decided(lines), _decided("\n".join(body for body in shown if body))) == []
