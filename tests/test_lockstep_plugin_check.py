"""sim_up.sh refuses LockStep on a plugin built before the SIM-67 patch (review, PR 74)."""
import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
HEADER = "Plugins/AirSim/Source/ThirdParty/AirSimAirLib/include/common/common_utils/ScheduledExecutor.hpp"


def _fn():
    src = (REPO / "scripts" / "sim_up.sh").read_text()
    i = src.index("lockstep_plugin_ok() {")
    return src[i:src.index("\n}\n", i) + 3]


@pytest.mark.parametrize("lockstep, header, ok", [
    (True, "std::mutex pause_mutex_;", True),
    (True, "std::mutex mutex_;", False),
    (False, "std::mutex mutex_;", True),
    (True, None, True),                       # plugin shipped without source: cannot tell
])
def test_old_plugin_is_refused_only_with_lockstep(tmp_path, lockstep, header, ok):
    settings = tmp_path / "s.json"
    settings.write_text(json.dumps({"Vehicles": {"PX4": {"LockStep": lockstep}}}))
    if header is not None:
        h = tmp_path / HEADER
        h.parent.mkdir(parents=True)
        h.write_text(header)
    r = subprocess.run(["bash", "-c", f'{_fn()}\nlockstep_plugin_ok "$1" "$2"', "_", str(settings), str(tmp_path)])
    assert (r.returncode == 0) is ok


def test_the_shipped_settings_turn_lockstep_on():
    vehicles = json.loads((REPO / "sim/ue5/settings.json").read_text())["Vehicles"]
    assert all(v["LockStep"] is True for v in vehicles.values() if v.get("VehicleType") == "PX4Multirotor")
