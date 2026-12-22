"""0012 patches a CRLF header, so its hunks must stay CRLF or every one of them is refused.

An edit to the patch's prose once rewrote them as LF. Every other check passed, because nothing here
applies patches: CI has no vendor/.                                              (SIM-67, PR 74)
"""
from pathlib import Path

PATCH = Path(__file__).resolve().parents[1] / "patches/cosys-airsim/0012-pause-timer-race.patch"


def test_0012_hunks_keep_the_crlf_of_the_file_they_patch():
    body = PATCH.read_bytes().split(b"\n@@ ", 1)[1].split(b"\n")[1:]
    lines = [l for l in body if l[:1] in (b" ", b"+", b"-")]
    assert len(lines) > 40
    assert all(l.endswith(b"\r") for l in lines), "LF hunks: patch(1) refuses them on the CRLF header"
