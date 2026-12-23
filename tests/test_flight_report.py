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


def _gate(tmp_path, runs):
    import json
    g = tmp_path / "x-gate.json"
    g.write_text(json.dumps({"scenario": "citysample-gate1", "runs": runs}))
    return str(g)


def test_gate_mode_keeps_the_gates_own_verdict_and_collisions(tmp_path):
    """The gate already scored each seed, collisions included; the report must not re-score."""
    g = _gate(tmp_path, [
        {"seed": 1, "passed": True, "void": False, "reason": "", "collisions": 0, "waypoint_errors_m": [0.2, 0.3]},
        {"seed": 2, "passed": False, "void": False, "reason": "3 collision(s) with BP_vehTruck", "collisions": 3},
        {"seed": 3, "passed": False, "void": True, "reason": "stack bring-up failed", "collisions": None},
        {"seed": 4, "passed": False, "void": False, "reason": "collision state unknown", "collisions": -1},
    ])
    e = {x[0]: x for x in fr.gate_entries(g)}
    assert [e[f"seed {i}"][3] for i in (1, 2, 3, 4)] == ["PASS", "FAIL", "VOID", "FAIL"]
    assert e["seed 2"][4] == "3 collision(s) with BP_vehTruck" and e["seed 2"][8] == "3"
    assert e["seed 3"][8] == "not measured" and "unknown" in e["seed 4"][8]


def test_gate_mode_rejects_evidence_written_after_the_gate(tmp_path, monkeypatch):
    import os, time
    monkeypatch.setattr(fr, "REPO", str(tmp_path))
    bag = tmp_path / "out" / "citysample-gate1-seed1"; bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("x")
    g = _gate(tmp_path, [{"seed": 1, "passed": True, "void": False, "reason": "",
                          "mcap": "out/citysample-gate1-seed1", "collisions": 0}])
    later = time.time() + 3600
    os.utime(bag / "metadata.yaml", (later, later))
    (entry,) = fr.gate_entries(g)
    assert entry[5] is None and any("later flight" in n for n in entry[7])


def test_gate_mode_rejects_evidence_older_than_the_gate(tmp_path, monkeypatch):
    """A seed whose bring-up failed must not show an earlier gate's flight."""
    import json, os, time
    monkeypatch.setattr(fr, "REPO", str(tmp_path))
    bag = tmp_path / "out" / "s-seed4"; bag.mkdir(parents=True)
    (bag / "metadata.yaml").write_text("x")
    old = time.time() - 86400
    os.utime(bag / "metadata.yaml", (old, old))
    g = tmp_path / "s-gate.json"
    g.write_text(json.dumps({"scenario": "s", "wall_seconds": 900, "runs": [
        {"seed": 4, "passed": False, "void": True, "reason": "bring-up", "mcap": "out/s-seed4"}]}))
    (entry,) = fr.gate_entries(str(g))
    assert entry[5] is None and any("earlier flight" in n for n in entry[7])


def test_gate_mode_does_not_call_a_partial_mission_complete(tmp_path):
    g = _gate(tmp_path, [
        {"seed": 1, "passed": False, "reason": "timeout", "waypoint_errors_m": [0.2],
         "waypoints_reached": 1, "waypoints_total": 4},
        {"seed": 2, "passed": False, "reason": "timeout", "waypoint_errors_m": [0.2]}])
    runs = [e[2] for e in fr.gate_entries(g)]
    assert [(r["waypoints_reached"], r["waypoints_total"]) for r in runs] == [(1, 4), (1, "?")]


def test_px4_warnings_read_a_log_file_directly(tmp_path):
    log = tmp_path / "citysample-gate1-seed4-px4.log"
    log.write_text("x WARN  [ekf2] no origin\n")
    assert dict(fr.px4_warnings(str(log))) == {"no origin": 1}


def test_soak_draws_recovery_and_freeze_apart(tmp_path):
    """A bring-up whose timeouts stop is a PASS; one that froze is a FAIL.      (SIM-67)"""
    line = "2026-12-22T09:32:{:02d}.294293165Z ERROR [simulator_mavlink] {}\n"
    (tmp_path / "001-px4.log").write_text(line.format(0, "start") + line.format(4, "poll timeout 0, 25")
                                          + line.format(30, "ready"))
    (tmp_path / "002-px4.log").write_text("".join(line.format(i, "poll timeout 0, 25") for i in range(0, 30)))
    (tmp_path / "soak.tsv").write_text(
        "n\tresult\tup_s\tpoll_timeouts\tlockstep_enabled\tlockstep_resets\tdown_rc\n"
        "1\tOK\t84\t1\t2\t1\t0\n2\tFROZEN\t200\t30\t1\t0\t0\n3\tFAILED\t9\t0\t0\t0\t0\n4\tOK\t80\t0\t1\t0\t1\n")
    got = fr.soak_entries(str(tmp_path))
    assert [e[1] for e in got] == ["PASS", "FAIL", "FAIL", "FAIL"]      # 4: teardown left something
    assert [round(t) for t in got[0][3]] == [4] and round(got[0][4]) == 30
    html, verdicts = fr.soak_html(str(tmp_path), [f"before={tmp_path}/002-px4.log"], "why")
    assert "1 of 4 PASS" in html and html.count("stroke:var(--bad)") == 1 + 30 + 30 and len(verdicts) == 4


def test_malformed_notes_are_refused_not_dropped(tmp_path, monkeypatch, capsys):
    """Notes without the "runs" key were ignored, and the report said "no tester note"."""
    notes = tmp_path / "n.json"
    notes.write_text('{"batch-1": "why it passed"}')
    monkeypatch.setattr("sys.argv", ["flight_report.py", "--title", "T", "--purpose", "P",
                                     "--out", str(tmp_path / "r.html"), "--notes", str(notes), "--soak", str(tmp_path)])
    with pytest.raises(SystemExit) as e:
        fr.main()
    assert e.value.code == 2 and "batch-1" in capsys.readouterr().err
    assert not (tmp_path / "r.html").exists()


def test_compare_is_scored_by_its_log_and_needs_timestamps(tmp_path):
    ok, bare = tmp_path / "ok.log", tmp_path / "bare.log"
    ok.write_text("2026-12-22T09:32:01.1Z poll timeout\n2026-12-22T09:32:30.1Z ready\n")
    bare.write_text("poll timeout\n" * 9)
    (tmp_path / "soak.tsv").write_text("n\tresult\tup_s\tlockstep_resets\tdown_rc\n1\tOK\t80\t0\t0\n")
    html, _ = fr.soak_html(str(tmp_path), [f"healthy={ok}"], "why")
    assert 'class="st-bad"' not in html
    with pytest.raises(SystemExit, match="no timestamped lines"):
        fr.poll_timeout_times(str(bare))


@pytest.mark.parametrize("notes, ok", [('{"runs": {}}', False), ('{"summary": []}', False), ('{"summary": " "}', False),
                                       ('{"summary": {"a": "b"}}', False), ('{"summary": [1]}', False),
                                       ('{"summary": "it works"}', True), ('{"summary": ["it works", "not flown"]}', True)])
def test_a_report_without_a_tldr_is_refused(tmp_path, monkeypatch, notes, ok):
    (tmp_path / "soak.tsv").write_text("n\tresult\tup_s\tlockstep_resets\tdown_rc\n1\tOK\t80\t0\t0\n")
    (tmp_path / "001-px4.log").write_text("2026-12-22T09:32:01.1Z ready\n")
    (tmp_path / "n.json").write_text(notes)
    out = tmp_path / "r.html"
    monkeypatch.setattr("sys.argv", ["x", "--title", "t", "--purpose", "p", "--out", str(out),
                                     "--notes", str(tmp_path / "n.json"), "--soak", str(tmp_path)])
    if ok:
        fr.main()
        assert "<b>TL;DR</b>" in out.read_text() and "it works" in out.read_text()
    else:
        with pytest.raises(SystemExit):
            fr.main()
        assert not out.exists()
