"""The test-report generator's verdict logic (the agentic rule: every simulator test gets one)."""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("flight_report", REPO / "scripts" / "flight_report.py")
fr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fr)


@pytest.mark.parametrize("run,verdict", [
    ({"outcome": "success"}, "PASS"),
    ({"outcome": "failure", "failure_reason": "timeout in state land"}, "FAIL"),
    ({"outcome": "void"}, "VOID"),
    ({"outcome": "failure", "void_reason": "sensor recorded nothing"}, "VOID"),
    ({}, "FAIL"),
])
def test_verdict(run, verdict):
    assert fr.verdict_of(run) == verdict


@pytest.mark.parametrize("reason,state", [
    ("timeout in state takeoff", "takeoff"),
    ("timeout in state land", "land"),
    ("sim_up.sh failed", "bring-up"),
])
def test_the_diagram_ends_where_the_runner_says(reason, state):
    run = {"outcome": "failure", "failure_reason": reason}
    assert fr.STATES[fr.end_state(run, "FAIL")] == state


def test_a_pass_completes_every_state():
    assert fr.STATES[fr.end_state({"outcome": "success"}, "PASS")] == "done"
    svg = fr.state_diagram({"outcome": "success"}, "PASS")
    assert "st-bad" not in svg and svg.count("st-ok") == len(fr.STATES)


def test_a_failure_marks_exactly_one_state_red():
    svg = fr.state_diagram({"outcome": "failure", "failure_reason": "timeout in state land"}, "FAIL")
    assert svg.count('class="st-bad"') == 1


def test_axis_ticks_cover_the_range():
    t = fr._ticks(-25.0, 30.0)
    assert t[0] >= -25.0 and t[-1] <= 30.0 and len(t) >= 3
