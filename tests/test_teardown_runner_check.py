"""sim_up.sh --down's "detached bring-up / runner" check (SIM-64, harness stress test 2026-12-22).

It must flag a process RUNNING sim_up.sh / run_scenario.py / run_gate.py, and nothing that merely
mentions one. Both directions were broken: the agent's own `bash -c "... sim_up.sh --down ..."`
tool shell was flagged on every scripted teardown, and a running Python runner was never seen at
all, because /proc/<pid>/exe resolves to python3.12, which the filter did not accept.
"""
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _find_runners_fn():
    src = (REPO / "scripts" / "sim_up.sh").read_text()
    i = src.index("find_runners() {")
    depth, j = 0, i
    for j in range(src.index("{", i), len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            break
    return src[i:j + 1]


def test_only_processes_running_a_runner_are_flagged(tmp_path):
    (tmp_path / "sim_up.sh").write_text("sleep 30\n")
    (tmp_path / "run_gate.py").write_text("import time; time.sleep(30)\n")
    # Own sessions, like a real detached runner: the check deliberately skips its own process
    # group (a `--down | tee` pipeline), and pytest's children would otherwise share it.
    def spawn(argv, **kw):
        return subprocess.Popen(argv, start_new_session=True, **kw)
    procs = {
        "mention": spawn(["bash", "-c", "sleep 30 # ./scripts/sim_up.sh --down; run_gate.py"]),
        "mention -lc": spawn(["bash", "-lc", "sleep 30; : ./scripts/sim_up.sh"]),
        "tail": spawn(["tail", "-f", str(REPO / "scripts" / "sim_up.sh")], stdout=subprocess.DEVNULL),
        "sim_up": spawn(["bash", str(tmp_path / "sim_up.sh")]),
        "run_gate": spawn([sys.executable, str(tmp_path / "run_gate.py")]),
        "run_gate -u": spawn([sys.executable, "-u", str(tmp_path / "run_gate.py")]),
        "run_gate -W": spawn([sys.executable, "-W", "ignore", str(tmp_path / "run_gate.py")]),
        "sim_up -euo": spawn(["bash", "-euo", "pipefail", str(tmp_path / "sim_up.sh")]),
    }
    try:
        time.sleep(0.5)
        r = subprocess.run(["bash", "-c", "set -euo pipefail\n" + _find_runners_fn() + '\nfind_runners; echo "$RUNNERS"'],
                           capture_output=True, text=True, timeout=60)
        flagged = set(r.stdout.split())
        want = {str(procs[k].pid) for k in procs if not k.startswith(("mention", "tail"))}
        dont = {str(procs[k].pid) for k in procs if k.startswith(("mention", "tail"))}
        assert want <= flagged, f"missed a running runner: {want - flagged}"
        assert not (dont & flagged), f"flagged a process that only mentions one: {dont & flagged}"
    finally:
        for p in procs.values():
            p.kill()
            p.wait()
