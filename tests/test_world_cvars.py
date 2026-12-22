"""SIM-62: Unreal console variables a scenario sets at bring-up (CitySample's moving traffic)."""
import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("run_scenario", REPO / "scripts" / "run_scenario.py")
rs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rs)


def test_world_cvars_become_name_value_pairs():
    sc = {"world_cvars": {"MassTraffic.NumTrafficVehiclesScale": 0, "a.b": 0.5, "c": "x"}}
    assert rs.world_cvar_args(sc) == ["MassTraffic.NumTrafficVehiclesScale=0", "a.b=0.5", "c=x"]


def test_no_world_cvars_means_no_arguments():
    assert rs.world_cvar_args({}) == []
    assert rs.world_cvar_args({"world_cvars": None}) == []


@pytest.mark.parametrize("bad", [{"world_cvars": ["a=1"]}, {"world_cvars": {"a": True}},
                                 {"world_cvars": {"a": [1]}}])
def test_malformed_world_cvars_are_refused(bad):
    with pytest.raises(ValueError):
        rs.world_cvar_args(bad)


def test_every_citysample_scenario_switches_moving_and_parked_vehicles_off():
    """Moving traffic hit seed 1 at the spawn point (SIM-62); a parked truck stopped seed 2's
    landing in every gate from 2026-09-01 (SIM-63)."""
    found = 0
    for p in sorted((REPO / "scenarios").glob("*.yaml")):
        sc = yaml.safe_load(p.read_text())
        if "CitySample" not in str(sc.get("world", "")):
            continue
        found += 1
        cv = sc.get("world_cvars") or {}
        assert cv.get("MassTraffic.NumTrafficVehiclesScale") == 0, p.name
        assert cv.get("MassTraffic.NumParkedVehiclesScale") == 0, p.name
    assert found >= 4


def _sim_up_parse(args):
    """Run sim_up.sh's own --cvar parsing and validation, extracted, without bringing anything up."""
    src = (REPO / "scripts" / "sim_up.sh").read_text().splitlines()
    def block(start):
        i = next(n for n, l in enumerate(src) if l.startswith(start))
        j = next(n for n in range(i, len(src)) if src[n] == "done")
        return "\n".join(src[i:j + 1])
    snippet = block("CVARS=()") + "\n" + block("# --cvar VALUES")
    prog = 'die(){ echo "DIE: $*"; exit 1; }; usage(){ :; }; set -- "$@"\n' + snippet + '\necho "$UE_CVAR_ARGS"'
    r = subprocess.run(["bash", "-c", prog, "_", *args], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def test_sim_up_turns_cvars_into_quoted_ini_overrides():
    rc, out = _sim_up_parse(["--cvar", "MassTraffic.NumTrafficVehiclesScale=0", "--cvar=a.b=1.5"])
    assert rc == 0
    assert out == ("'-ini:Engine:[ConsoleVariables]:MassTraffic.NumTrafficVehiclesScale=0' "
                   "'-ini:Engine:[ConsoleVariables]:a.b=1.5'")


@pytest.mark.parametrize("bad", ["x=1;echo", "x=$HOME", "bad name=1", "x='1'", "x=", "=1"])
def test_sim_up_refuses_cvars_that_would_be_shell_syntax(bad):
    """The value is pasted into a `bash -lc` string in another container."""
    rc, out = _sim_up_parse(["--cvar", bad])
    assert rc == 1 and out.startswith("DIE:"), (bad, out)


def test_python_and_sim_up_accept_and_refuse_the_same_values():
    """world_cvar_args checks at load what sim_up.sh would refuse at bring-up."""
    for pair in ["a.b=1", "MassTraffic.NumTrafficVehiclesScale=0", "c=2.5"]:
        assert rs.CVAR_RE.fullmatch(pair) and _sim_up_parse(["--cvar", pair])[0] == 0
    for pair in ["x=1;echo", "x=$HOME", "x=a b", "x=a:b", "x=", "=1"]:
        assert not rs.CVAR_RE.fullmatch(pair) and _sim_up_parse(["--cvar", pair])[0] == 1


def test_a_value_sim_up_would_refuse_is_a_config_error_at_load():
    with pytest.raises(ValueError):
        rs.world_cvar_args({"world_cvars": {"r.Foo": "a b"}})


def test_the_running_renderer_cvars_are_read_back_from_its_command():
    cmd = ('["bash","-lc","UnrealEditor /world/CitySample.uproject -game -settings=/settings.json '
           "'-ini:Engine:[ConsoleVariables]:MassTraffic.NumTrafficVehiclesScale=0' "
           "'-ini:Engine:[ConsoleVariables]:a.b=1'\"]")
    assert sorted(rs.CVAR_ARG_RE.findall(cmd)) == ["MassTraffic.NumTrafficVehiclesScale=0", "a.b=1"]


def test_a_reused_stack_without_the_scenario_cvars_is_refused(monkeypatch):
    """The SIM-62 failure must not come back through --no-restart / --reuse."""
    sc = {"world_cvars": {"MassTraffic.NumTrafficVehiclesScale": 0}}
    monkeypatch.setattr(rs, "running_world_cvars", lambda: [])
    with pytest.raises(rs.WorldMismatchError):
        rs.assert_reused_stack_cvars(sc)
    assert rs.assert_reused_stack_cvars(sc, force=True) == []
    monkeypatch.setattr(rs, "running_world_cvars", lambda: ["MassTraffic.NumTrafficVehiclesScale=0"])
    assert rs.assert_reused_stack_cvars(sc) == ["MassTraffic.NumTrafficVehiclesScale=0"]
    monkeypatch.setattr(rs, "running_world_cvars", lambda: None)      # docker cannot answer
    assert rs.assert_reused_stack_cvars(sc) is None

