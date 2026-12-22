"""The test-report generator's verdict logic (the agentic rule: every simulator test gets one)."""
import importlib.util
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("flight_report", REPO / "scripts" / "flight_report.py")
fr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fr)


GOOD = {"outcome": "success", "waypoints_total": 2, "waypoints_reached": 2,
        "waypoint_errors_m": [0.2, 0.3], "accept_radius_m": 1.0}


@pytest.mark.parametrize("run,verdict", [
    (GOOD, "PASS"),
    ({"outcome": "failure", "failure_reason": "timeout in state land"}, "FAIL"),
    ({"outcome": "void"}, "VOID"),
    ({"outcome": "failure", "void_reason": "sensor recorded nothing"}, "VOID"),
    ({"_missing": True}, "VOID"),                     # no record is the instrument, not a FAIL
])
def test_verdict(run, verdict):
    assert fr.verdict_of(run, {})[0] == verdict


@pytest.mark.parametrize("bad", [
    dict(GOOD, waypoint_errors_m=[0.2, 1.7]),         # outside the accept radius
    dict(GOOD, waypoint_errors_m=[0.2, None]),        # an unknown error is not a clean one
    dict(GOOD, waypoints_reached=1),
])
def test_a_controller_success_the_gate_would_fail_is_not_a_pass(bad):
    """The report scores like run_gate.check_run, not like the controller's own label."""
    v, why = fr.verdict_of(bad, {"tolerances": {"accept_radius_m": 1.0}})
    assert v == "FAIL" and why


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


def test_px4_warnings_keep_poll_timeouts_and_counts(tmp_path):
    (tmp_path / "px4.log").write_text(
        "x ERROR [simulator_mavlink] poll timeout 0, 25\n" * 3 + "x WARN  [health] Preflight Fail: baro\n")
    w = dict(fr.px4_warnings(str(tmp_path)))
    assert w["poll timeout 0, 25"] == 3 and w["Preflight Fail: baro"] == 1


def test_a_missing_px4_log_is_said_not_hidden(tmp_path):
    assert fr.px4_warnings(str(tmp_path)) is None


def test_evidence_from_a_later_flight_of_the_same_tag_is_rejected(tmp_path, monkeypatch):
    import os, time
    out = tmp_path / "out" / "sc-seed1"; out.mkdir(parents=True)
    (out / "metadata.yaml").write_text("x")
    run_dir = tmp_path / "run"; run_dir.mkdir()
    later = time.time(); earlier = later - 3600
    os.utime(out / "metadata.yaml", (later, later))
    monkeypatch.setattr(fr, "REPO", str(tmp_path))
    bag, video, notes = fr.find_evidence(str(run_dir), {"scenario": "sc", "seed": 1}, earlier)
    assert bag is None and any("later flight" in n for n in notes)
    bag, _, _ = fr.find_evidence(str(run_dir), {"scenario": "sc", "seed": 1}, later)
    assert bag == str(out)


def test_an_unreadable_bag_does_not_sink_the_batch(tmp_path):
    r = fr.read_bag(str(tmp_path / "not-a-bag"))
    assert r["pts"] == [] and r["error"]
