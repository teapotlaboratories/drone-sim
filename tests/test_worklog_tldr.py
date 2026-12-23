"""Every worklog has an HTML render, and every render opens with a TL;DR (owner, 2026-12-22).

Only worklogs from that day's SIM-67 one onward: the older ones are frozen.
"""
from pathlib import Path

WORKLOG = Path(__file__).resolve().parents[1] / "docs" / "worklog"
FIRST = "2026-12-22-sim67-pause-timer-race"


def test_every_new_worklog_has_a_render_that_opens_with_a_tldr():
    new = [p for p in WORKLOG.glob("20*.md") if p.stem == FIRST or p.stem[:10] > "2026-12-22"]
    assert new
    for md in new:
        render = WORKLOG / "html" / f"{md.stem}.html"
        assert render.exists(), f"{md.name} has no HTML render"
        body = render.read_text().split("<h1", 1)[1]
        assert "TL;DR" in body.split("<h2", 1)[0], f"{render.name}: no TL;DR before the first section"
