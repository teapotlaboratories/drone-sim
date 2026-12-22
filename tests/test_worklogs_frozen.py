"""A worklog already on main is frozen: never edited, renamed or deleted (CLAUDE.md hard stop 8).

Broken once without anyone noticing until review: PR 71 appended to the SIM-60 worklog after it
had reached main. Now it fails here instead. New worklogs and the index are free to change.
"""
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
EXEMPT = {"docs/worklog/html/index.html"}


def _git(*args):
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True)


def _base():
    for ref in ("origin/main", "main"):
        r = _git("merge-base", "HEAD", ref)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    return None


def test_no_worklog_already_on_main_is_changed():
    base = _base()
    if base is None:
        pytest.skip("no main to compare against (shallow clone or detached checkout)")
    # Against the WORKING TREE, so an uncommitted edit fails a local run too.
    r = _git("diff", "--name-status", "--diff-filter=MDR", base, "--", "docs/worklog/")
    assert r.returncode == 0, r.stderr
    changed = []
    for line in r.stdout.splitlines():
        parts = line.split("\t")
        path = parts[1]
        if path not in EXEMPT:
            changed.append(f"{parts[0]} {path}")
    assert not changed, ("worklogs already on main were changed -- add a NEW dated worklog "
                         "instead:\n  " + "\n  ".join(changed))
