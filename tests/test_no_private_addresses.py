"""This repository is PUBLIC: no real private-network address may be committed.

Twice now one was: the owner's NetBird overlay address in the docs and a sim_up.sh comment
(2026-09-01), and the workstation's LAN address in a worklog (PR 72, caught in review). Use a
placeholder such as `<overlay-ip>` or `<lan-ip>` instead. Generic, non-personal addresses that
explain a mechanism are listed in ALLOWED.
"""
import re
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
# RFC 1918 private ranges, plus the 100.64/10 carrier-grade NAT range (which overlays such as NetBird
# and Tailscale use).
PRIVATE = re.compile(r"\b(?:10\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])|192\.168"
                     r"|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))\.\d{1,3}\.\d{1,3}\b")
ALLOWED = {
    "172.17.0.2",   # Docker's default bridge address: the same on every machine
    "10.0.0.5",     # an example in sim_up.sh's DISCOVERY_SERVER error message
}


def test_no_private_network_address_is_committed():
    files = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True,
                           check=True).stdout.splitlines()
    hits = []
    for rel in files:
        p = REPO / rel
        if not p.is_file() or p.stat().st_size > 5_000_000:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue                                    # binary files
        for n, line in enumerate(text.splitlines(), 1):
            for m in PRIVATE.finditer(line):
                if m.group(0) not in ALLOWED:
                    hits.append(f"{rel}:{n}: {m.group(0)}")
    assert not hits, "private network addresses in a PUBLIC repo -- use a placeholder:\n  " + "\n  ".join(hits)
