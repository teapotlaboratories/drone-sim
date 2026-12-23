#!/usr/bin/env python3
"""One self-contained HTML report per simulator test.                         (agentic rule)

Every simulator test -- a gate, a scenario flight, a sortie, a verification flight, a bring-up
probe -- ends with a report a person can open and judge: a highlighted PASS / FAIL / VOID per
run, WHY it got that verdict, a diagram of where in the mission it ended, PX4's altitude over
time, and frames from the chase video. Images are embedded, so the file stands alone.

The MECHANICAL part is here and is the same every time. The EXPLANATION is the tester's: pass
--notes with a JSON file, {"summary": ["TL;DR point", ...], "runs": {"<run label>": "why ..."}}. A run without
a note still gets the runner's own failure reason -- but that says what timed out, not why,
which is the part a reader needs. The rule requires the note.

Runs INSIDE the drone-sim/ros2 image (rosbag2_py, ffmpeg); use scripts/flight_report.sh.

    flight_report.py --title T --purpose P --out out/reports/x.html [--notes n.json] \
        LABEL=RUN_DIR [LABEL=RUN_DIR ...]
    flight_report.py ... --soak SOAK_DIR [--compare LABEL=PX4_LOG]     # bring-ups, no flight

RUN_DIR holds what run_scenario.py writes: *-run.json, and -- when present -- the MCAP bag
directory (a subdirectory holding metadata.yaml), chase.mp4 (or *-chase.mp4) and px4.log.
"""
import argparse
import base64
import datetime as dt
import glob
import html
import json
import os
import subprocess
import sys
import tempfile

# The mission's states in the order the controller walks them. A "timeout in state X" failure
# ends the run in X, which is what the diagram colours.
STATES = ["bring-up", "arm", "takeoff", "waypoints", "land", "done"]


def esc(s):
    return html.escape(str(s), quote=True)


REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# A file in out/ written this long after the run record belongs to a LATER flight of the same
# tag: out/<scenario>-seed<N>* is rewritten by every flight of that seed.
SAME_RUN_SLACK_S = 120


def run_tag(run):
    return f"{run.get('scenario', 'scenario')}-seed{run.get('seed', '?')}"


def _same_run(path, run_mtime):
    return run_mtime is None or os.path.getmtime(path) <= run_mtime + SAME_RUN_SLACK_S


def find_evidence(run_dir, run, run_mtime):
    """(bag_dir, video, notes) for THIS run, never "the first file that sorts".   (review, PR 71)

    Looked up by the run's own tag: first in RUN_DIR (where a tester copies them), then where
    run_scenario.py itself writes them (<repo>/out/<tag>, and the run record's chase_video) --
    the latter accepted only if not written after the run record, i.e. not by a later flight.
    """
    tag, notes = run_tag(run), []
    bag = None
    for cand in (os.path.join(run_dir, tag), os.path.join(REPO, "out", tag)):
        if os.path.exists(os.path.join(cand, "metadata.yaml")):
            if cand.startswith(run_dir) or _same_run(os.path.join(cand, "metadata.yaml"), run_mtime):
                bag = cand
                break
            notes.append(f"bag {cand} is from a later flight of {tag}; not used")
    video = None
    for cand in (os.path.join(run_dir, "chase.mp4"), os.path.join(run_dir, f"{tag}-chase.mp4"),
                 run.get("chase_video") or ""):
        if cand and os.path.exists(cand):
            if cand.startswith(run_dir) or _same_run(cand, run_mtime):
                video = cand
                break
            notes.append(f"video {cand} is from a later flight of {tag}; not used")
    return bag, video, notes


def read_bag(bag):
    """PX4 local position and arming, in PX4 time from arming. None if unreadable."""
    try:
        return _read_bag(bag)
    except Exception as exc:            # a truncated or foreign bag must not sink the batch
        return {"pts": [], "armed": False, "error": f"{type(exc).__name__}: {exc}"}


def _read_bag(bag):
    try:
        import rosbag2_py
        from rclpy.serialization import deserialize_message
        from rosidl_runtime_py.utilities import get_message
    except ImportError:
        return {"pts": [], "armed": False, "error": "no ROS 2 bag reader (run via flight_report.sh)"}
    r = rosbag2_py.SequentialReader()
    r.open(rosbag2_py.StorageOptions(uri=bag, storage_id="mcap"),
           rosbag2_py.ConverterOptions("cdr", "cdr"))
    types = {t.name: t.type for t in r.get_all_topics_and_types()}
    want = {"/fmu/out/vehicle_local_position", "/fmu/out/vehicle_status_v1"}
    lp, st = [], []
    while r.has_next():
        topic, data, _ = r.read_next()
        if topic in want:
            m = deserialize_message(data, get_message(types[topic]))
            (lp if topic.endswith("position") else st).append(m)
    if not lp:
        return {"pts": [], "armed": False, "error": "no /fmu/out/vehicle_local_position in the bag"}
    armed = next((m for m in st if m.arming_state == 2), None)
    t0 = (armed.armed_time or armed.timestamp) if armed else lp[0].timestamp
    pts = [((m.timestamp - t0) / 1e6, -m.z, m.vz) for m in lp]   # NED z -> height up
    return {"pts": pts, "armed": armed is not None}


def frames(video, n=6, width=960):
    """n evenly spaced JPEG frames as data URIs, plus the video's duration."""
    if not video:
        return [], None
    try:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                    "-of", "csv=p=0", video], capture_output=True, text=True,
                                   timeout=60).stdout.strip())
    except (ValueError, subprocess.TimeoutExpired):
        return [], None
    out = []
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(n):
            t = dur * (0.03 + 0.94 * i / (n - 1))
            f = os.path.join(tmp, f"f{i}.jpg")
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}",
                            "-i", video, "-frames:v", "1", "-vf", f"scale={width}:-1",
                            "-q:v", "5", "-y", f], timeout=120)
            if os.path.exists(f):
                out.append((t, "data:image/jpeg;base64," + base64.b64encode(open(f, "rb").read()).decode()))
    return out, dur


def verdict_of(run, scenario=None):
    """(verdict, reason). VOID first: no record, or a run the harness voided, is the
    instrument's or the environment's, never the stack's (VOID != FAIL). Otherwise the GATE'S
    OWN rule, run_gate.check_run, not the controller's `outcome` label.         (review, PR 71)
    Collisions are passed as 0 because run_scenario.py does not measure them -- the report says
    so on the page rather than implying they were checked."""
    if run.get("_missing"):
        return "VOID", "no run record found in the run directory"
    o = (run.get("outcome") or "").lower()
    if o in ("void", "voided") or run.get("void_reason"):
        return "VOID", run.get("void_reason") or "voided by the harness"
    ok, why = _check_run()(run, scenario or {}, 0)
    return ("PASS", "") if ok else ("FAIL", why)


def _check_run():
    import importlib.util
    import sys as _sys
    _sys.path.insert(0, os.path.join(REPO, "scripts"))
    spec = importlib.util.spec_from_file_location("run_gate", os.path.join(REPO, "scripts", "run_gate.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.check_run


def load_scenario(name):
    path = os.path.join(REPO, "scenarios", f"{name}.yaml")
    if not name or not os.path.exists(path):
        return {}
    import yaml
    return yaml.safe_load(open(path)) or {}


def end_state(run, verdict):
    """Index into STATES where the run ended, from the runner's own failure reason."""
    if verdict == "PASS":
        return len(STATES) - 1
    reason = (run.get("failure_reason") or "").lower()
    for key, idx in (("takeoff", 2), ("arm", 1), ("waypoint", 3), ("hover", 3), ("mission", 3),
                     ("land", 4), ("sim_up", 0), ("bring", 0), ("origin", 0)):
        if key in reason:
            return idx
    return 3 if (run.get("waypoints_reached") or 0) else 1


def state_diagram(run, verdict):
    stop = end_state(run, verdict)
    w, h, bw = 960, 92, 140
    gap = (w - 20 - bw * len(STATES)) / (len(STATES) - 1)
    parts = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Mission states, ending in '
             f'{esc(STATES[stop])} ({verdict})">']
    for i, s in enumerate(STATES):
        x = 10 + i * (bw + gap)
        if verdict == "PASS" or i < stop:
            cls = "st-ok"
        elif i == stop:
            cls = "st-bad" if verdict == "FAIL" else "st-void"
        else:
            cls = "st-off"
        parts.append(f'<rect class="{cls}" x="{x:.0f}" y="18" width="{bw}" height="44" rx="3"/>'
                     f'<text class="st-t" x="{x + bw / 2:.0f}" y="45" text-anchor="middle">{esc(s)}</text>')
        if i < len(STATES) - 1:
            x2 = x + bw
            parts.append(f'<line class="st-e" x1="{x2:.0f}" y1="40" x2="{x2 + gap:.0f}" y2="40"/>')
    label = "completed" if verdict == "PASS" else f"ended in {STATES[stop]}"
    parts.append(f'<text class="ax" x="10" y="84">{esc(label)}</text></svg>')
    return "".join(parts)


def altitude_svg(bag):
    if not bag or not bag.get("pts"):
        return '<p class="muted">No bag, so no altitude trace.</p>'
    pts = bag["pts"]
    W, H, L, B = 960, 260, 52, 30
    t_min, t_max = min(p[0] for p in pts), max(p[0] for p in pts)
    a_min, a_max = min(0.0, min(p[1] for p in pts)), max(1.0, max(p[1] for p in pts))
    pad = (a_max - a_min) * 0.08
    a_min, a_max = a_min - pad, a_max + pad
    sx = lambda t: L + (t - t_min) / max(1e-9, t_max - t_min) * (W - L - 10)
    sy = lambda a: 10 + (a_max - a) / max(1e-9, a_max - a_min) * (H - B - 10)
    step = max(1, len(pts) // 900)
    poly = " ".join(f"{sx(t):.1f},{sy(a):.1f}" for t, a, _ in pts[::step])
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="PX4 estimated height above take-off '
         f'against time from arming">']
    for a in _ticks(a_min, a_max):
        g.append(f'<line class="grid" x1="{L}" y1="{sy(a):.1f}" x2="{W - 10}" y2="{sy(a):.1f}"/>'
                 f'<text class="ax" x="{L - 6}" y="{sy(a) + 4:.1f}" text-anchor="end">{a:g} m</text>')
    for t in _ticks(t_min, t_max):
        g.append(f'<text class="ax" x="{sx(t):.1f}" y="{H - 8}" text-anchor="middle">{t:g} s</text>')
    g.append(f'<line class="zero" x1="{L}" y1="{sy(0):.1f}" x2="{W - 10}" y2="{sy(0):.1f}"/>')
    g.append(f'<polyline class="trace" points="{poly}"/>')
    end_t, end_a, end_vz = pts[-1]
    g.append(f'<circle class="endpt" cx="{sx(end_t):.1f}" cy="{sy(end_a):.1f}" r="5"/>'
             f'<text class="ax" x="{min(sx(end_t), W - 200):.1f}" y="{sy(end_a) - 10:.1f}">'
             f'end {end_a:+.2f} m, vz {end_vz:+.2f} m/s</text></svg>')
    return "".join(g)


def _ticks(lo, hi, n=5):
    span = hi - lo
    if span <= 0:
        return [lo]
    raw = span / n
    mag = 10 ** int(f"{raw:e}".split("e")[1])
    step = min((m * mag for m in (1, 2, 5, 10) if m * mag >= raw), default=mag * 10)
    start = step * int(lo / step)
    out, v = [], start
    while v <= hi + 1e-9:
        if v >= lo - 1e-9:
            out.append(round(v, 6))
        v += step
    return out


def px4_warnings(run_dir, limit=20):
    """Every unique WARN/ERROR with its count, in order of first appearance. Nothing is dropped
    by content: `poll timeout` is the lockstep-stall signature settings.json tells readers to
    look for, and a cap on the first N hid late-flight warnings.                (review, PR 71)"""
    # A run directory (its px4.log), or the log file itself (a gate record's px4_log).
    p = run_dir if os.path.isfile(run_dir) else os.path.join(run_dir, "px4.log")
    if not os.path.exists(p):
        return None
    counts = {}
    for line in open(p, errors="replace"):
        if "WARN" in line or "ERROR" in line:
            msg = line.split("]", 2)[-1].strip() if "]" in line else line.strip()
            counts[msg] = counts.get(msg, 0) + 1
    items = list(counts.items())
    return items if len(items) <= limit else items[:limit // 2] + [("…", 0)] + items[-limit // 2:]


CSS = """
:root{--bg:#F6F4EF;--panel:#FFFFFF;--ink:#1D1F21;--ink2:#5A5F66;--line:#D8D4CB;
--ok:#2F7A35;--okbg:#E4F2E1;--bad:#B3261E;--badbg:#FBE4E1;--void:#A06A00;--voidbg:#FDF1D8;--acc:#1E6FA8}
@media (prefers-color-scheme: dark){:root:not([data-theme="light"]){--bg:#15171A;--panel:#1E2125;--ink:#E8E6E1;
--ink2:#A3A8AF;--line:#33373D;--ok:#6CC070;--okbg:#1D3020;--bad:#F2887E;--badbg:#3A1E1C;--void:#E8B54A;--voidbg:#3A2E14;--acc:#6FB3E6;color-scheme:dark}}
:root[data-theme="dark"]{--bg:#15171A;--panel:#1E2125;--ink:#E8E6E1;--ink2:#A3A8AF;--line:#33373D;--ok:#6CC070;
--okbg:#1D3020;--bad:#F2887E;--badbg:#3A1E1C;--void:#E8B54A;--voidbg:#3A2E14;--acc:#6FB3E6;color-scheme:dark}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.55 "Public Sans",Helvetica,Arial,sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding-block:24px 64px;padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
h1,h2{text-wrap:balance}td,th{font-variant-numeric:tabular-nums}
h1{font-size:28px;margin:6px 0 4px}h2{font-size:20px;margin:36px 0 10px}h3{font-size:16px;margin:18px 0 6px}
.eyebrow{font:12px "IBM Plex Mono",ui-monospace,monospace;color:var(--ink2);letter-spacing:.04em}
.muted{color:var(--ink2)}code{font:13px "IBM Plex Mono",ui-monospace,monospace}
table{border-collapse:collapse;width:100%;background:var(--panel)}th,td{border:1px solid var(--line);
padding:7px 10px;text-align:left;vertical-align:top}th{font-size:13px;color:var(--ink2)}
.tw{overflow-x:auto}
.badge{display:inline-block;font:700 13px "IBM Plex Mono",monospace;padding:2px 10px;border-radius:3px}
.PASS{color:var(--ok);background:var(--okbg)}.FAIL{color:var(--bad);background:var(--badbg)}
.VOID{color:var(--void);background:var(--voidbg)}
.run{background:var(--panel);border:1px solid var(--line);border-left:6px solid var(--line);
padding:14px 18px;margin:22px 0;border-radius:3px}
.run.PASS{border-left-color:var(--ok)}.run.FAIL{border-left-color:var(--bad)}.run.VOID{border-left-color:var(--void)}
.why{padding:10px 14px;margin:10px 0;border-radius:3px;font-size:15px}
.why.PASS{background:var(--okbg)}.why.FAIL{background:var(--badbg)}.why.VOID{background:var(--voidbg)}
.why ul{margin:4px 0 0;padding-left:20px}.why li{margin:3px 0}
.why b{display:block;font:700 12px "IBM Plex Mono",monospace;letter-spacing:.05em;margin-bottom:2px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:8px;margin:10px 0}
.tile{border:1px solid var(--line);padding:8px 10px;border-radius:3px}
.tile .k{font-size:12px;color:var(--ink2)}.tile .v{font:600 16px "IBM Plex Mono",monospace;overflow-wrap:anywhere}
svg{width:100%;height:auto;display:block}
.st-ok{fill:var(--okbg);stroke:var(--ok);stroke-width:2}.st-bad{fill:var(--badbg);stroke:var(--bad);stroke-width:3}
.st-void{fill:var(--voidbg);stroke:var(--void);stroke-width:3}.st-off{fill:none;stroke:var(--line);stroke-width:1.5;stroke-dasharray:4 3}
.st-t{font:600 14px "IBM Plex Mono",monospace;fill:var(--ink)}.st-e{stroke:var(--ink2);stroke-width:1.5}
.ax{font:11px "IBM Plex Mono",monospace;fill:var(--ink2)}.grid{stroke:var(--line);stroke-width:1}
.zero{stroke:var(--ink2);stroke-width:1;stroke-dasharray:4 3}.trace{fill:none;stroke:var(--acc);stroke-width:2}
.endpt{fill:var(--acc)}
.frames{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:6px}
.frames figure{margin:0}.frames img{width:100%;display:block;border-radius:2px;cursor:zoom-in}
.frames img:focus-visible{outline:3px solid var(--acc);outline-offset:2px}
.lb{position:fixed;inset:0;background:#08090b;display:none;z-index:50;user-select:none}
.lb.open{display:block}
.lb-stage{position:absolute;inset:0 0 56px 0;overflow:hidden;display:flex;align-items:center;justify-content:center;touch-action:none}
.lb-stage img{max-width:100%;max-height:100%;transform-origin:0 0;cursor:grab;will-change:transform}
.lb-stage img.drag{cursor:grabbing}
.lb button{position:absolute;background:rgba(255,255,255,.12);color:#fff;border:1px solid rgba(255,255,255,.28);
border-radius:4px;font:600 22px/1 "IBM Plex Mono",monospace;cursor:pointer;min-width:48px;min-height:48px}
.lb button:hover,.lb button:focus-visible{background:rgba(255,255,255,.26);outline:none}
.lb-prev{left:calc(12px + env(safe-area-inset-left,0px));top:50%;transform:translateY(-50%)}.lb-next{right:calc(12px + env(safe-area-inset-right,0px));top:50%;transform:translateY(-50%)}
.lb-close{right:calc(12px + env(safe-area-inset-right,0px));top:calc(12px + env(safe-area-inset-top,0px))}
.lb-bar{position:absolute;left:0;right:0;bottom:0;height:56px;background:#0b0c0e;border-top:1px solid #2a2d31;display:flex;align-items:center;gap:10px;padding:0 max(12px,env(safe-area-inset-right,0px)) env(safe-area-inset-bottom,0px) max(12px,env(safe-area-inset-left,0px));color:#ddd;
font:13px "IBM Plex Mono",monospace}
.lb-bar button{position:static;font-size:18px;min-width:40px;min-height:40px}
.lb-cap{flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.frames figcaption{font:11px "IBM Plex Mono",monospace;color:var(--ink2)}
ul.warn{margin:6px 0;padding-left:20px;font:12px "IBM Plex Mono",monospace;color:var(--ink2)}
footer{margin-top:40px;font-size:12px;color:var(--ink2)}
"""


# Full-screen viewer for every chase frame on the page: click (or Enter) opens, the left/right
# buttons and arrow keys step through ALL frames in page order, wheel / double-click / +/- zoom
# at the pointer, drag pans while zoomed, 0 resets, Esc closes. No libraries: the file stays
# self-contained.
LIGHTBOX = """<div class="lb" id="lb" role="dialog" aria-modal="true" aria-label="Frame viewer">
<div class="lb-stage" id="lbStage"><img id="lbImg" alt=""></div>
<button class="lb-prev" id="lbPrev" aria-label="Previous frame">&#8592;</button>
<button class="lb-next" id="lbNext" aria-label="Next frame">&#8594;</button>
<button class="lb-close" id="lbClose" aria-label="Close viewer">&#10005;</button>
<div class="lb-bar"><span class="lb-cap" id="lbCap"></span><span id="lbPos"></span>
<button id="lbOut" aria-label="Zoom out">&minus;</button><span id="lbZoom">100%</span>
<button id="lbIn" aria-label="Zoom in">+</button><button id="lbFit" aria-label="Reset zoom">fit</button></div></div>
<script>
(function(){
  var imgs=[].slice.call(document.querySelectorAll('img.zoomable'));
  var lb=document.getElementById('lb'),st=document.getElementById('lbStage'),im=document.getElementById('lbImg'),
      cap=document.getElementById('lbCap'),pos=document.getElementById('lbPos'),zl=document.getElementById('lbZoom');
  var i=0,s=1,x=0,y=0,drag=null,opener=null;
  function apply(){im.style.transform='translate('+x+'px,'+y+'px) scale('+s+')';zl.textContent=Math.round(s*100)+'%';}
  function reset(){s=1;x=0;y=0;apply();}
  function show(n){i=(n+imgs.length)%imgs.length;im.src=imgs[i].src;im.alt=imgs[i].alt;
    cap.innerHTML=imgs[i].getAttribute('data-caption')||'';pos.textContent=(i+1)+' / '+imgs.length;reset();}
  function open(n){opener=document.activeElement;lb.classList.add('open');document.body.style.overflow='hidden';show(n);
    document.getElementById('lbNext').focus();}
  function close(){lb.classList.remove('open');document.body.style.overflow='';if(opener&&opener.focus)opener.focus();}
  // Zoom about a point given in stage coordinates, keeping that point fixed on screen.
  function zoomAt(f,px,py){var r=im.getBoundingClientRect(),sr=st.getBoundingClientRect();
    var ox=r.left-sr.left-x, oy=r.top-sr.top-y;           // image's untransformed offset in the stage
    var ns=Math.min(8,Math.max(1,s*f));
    if(px===undefined){px=sr.width/2;py=sr.height/2;}
    var ix=(px-ox-x)/s, iy=(py-oy-y)/s;                   // point in image pixels at the current zoom
    x=px-ox-ix*ns; y=py-oy-iy*ns; s=ns; if(s===1){x=0;y=0;} apply();}
  imgs.forEach(function(el,n){el.addEventListener('click',function(){open(n);});
    el.addEventListener('keydown',function(e){if(e.key==='Enter'||e.key===' '){e.preventDefault();open(n);}});});
  document.getElementById('lbPrev').onclick=function(){show(i-1);};
  document.getElementById('lbNext').onclick=function(){show(i+1);};
  document.getElementById('lbClose').onclick=close;
  document.getElementById('lbIn').onclick=function(){zoomAt(1.5);};
  document.getElementById('lbOut').onclick=function(){zoomAt(1/1.5);};
  document.getElementById('lbFit').onclick=reset;
  st.addEventListener('wheel',function(e){e.preventDefault();var sr=st.getBoundingClientRect();
    zoomAt(e.deltaY<0?1.2:1/1.2,e.clientX-sr.left,e.clientY-sr.top);},{passive:false});
  im.addEventListener('dblclick',function(e){var sr=st.getBoundingClientRect();
    if(s>1)reset();else zoomAt(2.5,e.clientX-sr.left,e.clientY-sr.top);});
  im.addEventListener('pointerdown',function(e){if(s<=1)return;e.preventDefault();drag={px:e.clientX,py:e.clientY,x:x,y:y};
    im.classList.add('drag');im.setPointerCapture(e.pointerId);});
  im.addEventListener('pointermove',function(e){if(!drag)return;x=drag.x+e.clientX-drag.px;y=drag.y+e.clientY-drag.py;apply();});
  im.addEventListener('pointerup',function(){drag=null;im.classList.remove('drag');});
  st.addEventListener('click',function(e){if(e.target===st)close();});   // click the dark margin to close
  document.addEventListener('keydown',function(e){if(!lb.classList.contains('open'))return;
    if(e.key==='Escape')close();else if(e.key==='ArrowLeft')show(i-1);else if(e.key==='ArrowRight')show(i+1);
    else if(e.key==='+'||e.key==='=')zoomAt(1.5);else if(e.key==='-')zoomAt(1/1.5);else if(e.key==='0')reset();});
})();
</script>"""


def dir_entry(spec):
    """One LABEL=RUN_DIR argument -> a report entry, scored with run_gate.check_run."""
    label, _, d = spec.partition("=")
    if not d:
        sys.exit(f"bad run spec {spec!r}: want LABEL=RUN_DIR")
    d = os.path.abspath(d)
    jf = sorted(glob.glob(os.path.join(d, "*-run.json")))
    if len(jf) > 1:
        sys.exit(f"{d} holds {len(jf)} run records; give each run its own directory")
    run = json.load(open(jf[0])) if jf else {"_missing": True}
    run_mtime = os.path.getmtime(jf[0]) if jf else None
    verdict, reason = verdict_of(run, load_scenario(run.get("scenario", "")))
    bag_dir, video, notes = find_evidence(d, run, run_mtime) if jf else (None, None, [])
    return label, d, run, verdict, reason, bag_dir, video, notes, "not measured (gate witness only)"


def _host_path(p):
    """The gate records evidence as the containers see it (/out/...); <repo>/out is the same."""
    if not p:
        return None
    p = str(p)
    if p.startswith("/out/"):
        p = os.path.join(REPO, "out", p[len("/out/"):])
    elif not os.path.isabs(p):
        p = os.path.join(REPO, p)            # the gate records bag directories repo-relative
    return p


def gate_entries(gate_json):
    """A run_gate.py record -> one entry per seed, with the GATE'S OWN verdict.   (stress test)

    The gate already scored every seed with check_run AND its collision witness, and voided the
    ones the instrument or bring-up lost. Re-deriving a verdict here would risk two scores for
    one run, so the record's own `void` / `passed` / `reason` are used as they stand.
    """
    g = json.load(open(gate_json))
    d = os.path.dirname(os.path.abspath(gate_json))
    g_mtime = os.path.getmtime(gate_json)
    began = g_mtime - g["wall_seconds"] if g.get("wall_seconds") else None
    out = []
    for r in g.get("runs") or []:
        seed = r.get("seed", "?")
        verdict = "VOID" if r.get("void") else "PASS" if r.get("passed") else "FAIL"
        reason = r.get("reason") or ""
        errs = r.get("waypoint_errors_m") or []
        run = {"seed": seed, "scenario": g.get("scenario"), "wall_seconds": r.get("seconds"),
               "max_pose_split_m": r.get("max_pose_split_m"), "failure_reason": reason,
               # One error is logged per waypoint REACHED, so their count is a total only for a
               # pass; records from before 2026-12-22 carry nothing better.
               "waypoints_reached": r["waypoints_reached"] if r.get("waypoints_reached") is not None else len(errs),
               "waypoints_total": r.get("waypoints_total") or (len(errs) if verdict == "PASS" else "?")}
        notes = []
        bag = _host_path(r.get("mcap"))
        if bag and bag.endswith(".mcap"):
            bag = os.path.dirname(bag)
        if bag and not os.path.exists(os.path.join(bag, "metadata.yaml")):
            notes.append(f"bag {bag} not found"); bag = None
        video = _host_path(r.get("chase_video"))
        if video and not os.path.exists(video):
            notes.append(f"chase video {video} not found"); video = None
        for what, path in (("bag", bag and os.path.join(bag, "metadata.yaml")), ("video", video)):
            if path and os.path.getmtime(path) > g_mtime + SAME_RUN_SLACK_S:
                notes.append(f"{what} {path} was written after the gate record: a later flight; not used")
            elif path and began and os.path.getmtime(path) < began - SAME_RUN_SLACK_S:
                notes.append(f"{what} {path} is older than the gate: an earlier flight; not used")
            else:
                continue
            bag = None if what == "bag" else bag
            video = None if what == "video" else video
        c = r.get("collisions")
        collisions = ("not measured" if c is None else "unknown (witness never armed)" if c == -1
                      else str(c))
        logs = _host_path(r.get("px4_log"))
        out.append((f"seed {seed}", logs if logs and os.path.exists(logs) else d,
                    run, verdict, reason, bag, video, notes, collisions))
    if not out:
        sys.exit(f"{gate_json} has no runs")
    return out




def poll_timeout_times(px4_log):
    """(seconds from PX4's first log line to each `poll timeout`, log length). `docker logs -t` lines."""
    t0 = last = None
    hits = []
    for line in open(px4_log, errors="replace"):
        try:
            t = dt.datetime.fromisoformat(line.split(" ", 1)[0][:26]).timestamp()
        except ValueError:
            continue
        t0 = t if t0 is None else t0
        last = t
        if "poll timeout" in line:
            hits.append(t - t0)
    if t0 is None:
        sys.exit(f"{px4_log} has no timestamped lines: save it with `docker logs -t`")
    return hits, last - t0


def soak_entries(soak_dir):
    """bringup_soak.sh's soak.tsv -> [(label, verdict, row, hits, seconds)]."""
    lines = open(os.path.join(soak_dir, "soak.tsv")).read().splitlines()
    keys, out = lines[0].split("\t"), []
    for line in lines[1:]:
        r = dict(zip(keys, line.split("\t")))
        log = os.path.join(soak_dir, f"{int(r['n']):03d}-px4.log")
        hits, secs = poll_timeout_times(log) if os.path.exists(log) else ([], 0.0)
        # Coming up IS the test here, so a bring-up that failed any way is a FAIL, not a VOID, and
        # so is one that came up but left something running.                    (review, PR 74)
        verdict = "PASS" if r["result"] == "OK" and r["down_rc"] == "0" else "FAIL"
        out.append((f"bring-up {r['n']}", verdict, r, hits, secs))
    if not out:
        sys.exit(f"{soak_dir}/soak.tsv has no bring-ups")
    return out


def soak_svg(rows):
    """One row per bring-up: PX4's time along the bar, a tick for every poll timeout."""
    W, L, RH = 960, 190, 20
    H = 10 + RH * len(rows) + 28
    span = max([secs for *_, secs in rows] + [1.0])
    sx = lambda t: L + t / span * (W - L - 12)
    g = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="PX4 sensor timeouts over time, one row per bring-up">']
    for t in _ticks(0, span):
        g.append(f'<line class="grid" x1="{sx(t):.1f}" y1="6" x2="{sx(t):.1f}" y2="{H - 24}"/>'
                 f'<text class="ax" x="{sx(t):.1f}" y="{H - 8}" text-anchor="middle">{t:g} s</text>')
    cls = {"PASS": "st-ok", "FAIL": "st-bad", "VOID": "st-void"}
    for i, (label, verdict, hits, secs) in enumerate(rows):
        y = 10 + i * RH
        g.append(f'<text class="ax" x="{L - 8}" y="{y + 12}" text-anchor="end">{esc(label)}</text>'
                 f'<rect class="{cls[verdict]}" style="stroke-width:1" x="{L}" y="{y + 2}" '
                 f'width="{max(1.0, sx(secs) - L):.1f}" height="{RH - 6}"/>')
        g += [f'<line x1="{sx(t):.1f}" y1="{y + 2}" x2="{sx(t):.1f}" y2="{y + RH - 4}" '
              'style="stroke:var(--bad);stroke-width:1.6"/>' for t in hits]
    return "".join(g) + "</svg>"


def soak_html(soak_dir, compare, note):
    """(section html, verdicts) for a bring-up soak: no flight, so no altitude or mission."""
    entries = soak_entries(soak_dir)
    verdicts = [e[1] for e in entries]
    rows = []
    for spec in compare:
        label, _, log = spec.partition("=")
        hits, secs = poll_timeout_times(log)
        rows.append((label, "FAIL" if hits and secs - hits[-1] < 3 else "PASS", hits, secs))   # froze, or not
    rows += [(label, v, hits, secs) for label, v, _, hits, secs in entries]
    worst = "FAIL" if "FAIL" in verdicts else "VOID" if "VOID" in verdicts else "PASS"
    body = "".join(
        f'<tr><td>{esc(label)}</td><td><span class="badge {v}">{v}</span></td><td>{esc(r["result"])}</td>'
        f'<td>{esc(r["up_s"])} s</td><td>{len(hits)}</td><td>{f"{hits[-1]:.0f} of {secs:.0f} s" if hits else "—"}</td>'
        f'<td>{esc(r["lockstep_resets"])}</td><td>{"clean" if r["down_rc"] == "0" else "NOT CLEAN"}</td></tr>'
        for label, v, r, hits, secs in entries)
    # One still per bring-up, when bringup_soak.sh had a display to photograph.
    shots = []
    for label, v, r, *_ in entries:
        f = os.path.join(soak_dir, f"{int(r['n']):03d}-frame.jpg")
        if os.path.exists(f):
            src = "data:image/jpeg;base64," + base64.b64encode(open(f, "rb").read()).decode()
            shots.append(f'<figure><img class="zoomable" tabindex="0" src="{src}" alt="{esc(label)}: chase view" '
                         f'data-caption="{esc(label)} &middot; {v}"><figcaption>{esc(label)}</figcaption></figure>')
    html_ = (f'<section class="run {worst}" id="{esc(os.path.basename(soak_dir))}"><h2 style="margin-top:0">{esc(os.path.basename(soak_dir))} &nbsp;<span class="badge {worst}">'
             f'{verdicts.count("PASS")} of {len(verdicts)} PASS</span></h2>'
             f'<div class="why {worst}"><b>WHY</b>{esc(note)}</div>'
             "<h3>When PX4 timed out waiting for the simulator</h3>"
             '<p class="muted">Each bar is one bring-up, from PX4\'s first log line. Each tick is one '
             "<code>poll timeout</code>. Ticks that stop are a recovery; ticks to the end of the bar are a freeze.</p>"
             + soak_svg(rows) +
             '<h3>Every bring-up</h3><div class="tw"><table><thead><tr><th>Run</th><th>Verdict</th><th>Result</th>'
             "<th>Time to ready</th><th>PX4 timeouts</th><th>Last one at</th><th>Lockstep resets</th><th>Teardown</th></tr></thead>"
             f"<tbody>{body}</tbody></table></div>"
             "<h3>Chase camera</h3>"
             + (f'<div class="frames">{"".join(shots)}</div>' if shots
                else '<p class="muted">Not captured: nothing flew.</p>')
             + f'<p class="muted">Evidence: <code>{esc(soak_dir)}</code></p></section>')
    return html_, verdicts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("runs", nargs="*", help="LABEL=RUN_DIR (one run record per directory)")
    ap.add_argument("--gate", help="a run_gate.py record (<scenario>-gate.json): one section per seed, "
                                   "scored by the gate itself, collisions included")
    ap.add_argument("--soak", action="append", default=[], metavar="DIR",
                    help="a bringup_soak.sh output directory: bring-ups without a flight. Repeatable; "
                         "its --notes key is the directory's name")
    ap.add_argument("--compare", action="append", default=[], metavar="LABEL=PX4_LOG",
                    help="with --soak: another bring-up's PX4 log, drawn above the soak for contrast")
    # A NAME, two to four words ("Traffic Off Verification"), not "SIM-62: what it did": the
    # report is shared as an artifact, where the title is its name in a gallery of many.
    ap.add_argument("--title", required=True)
    ap.add_argument("--purpose", required=True, help="what this test was for, one or two sentences")
    ap.add_argument("--notes", required=True, help="JSON: {summary: the TL;DR, a string or a list of points; runs: {label: why}}")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    if a.compare and not a.soak:
        ap.error("--compare needs --soak")
    notes = json.load(open(a.notes))
    unknown = sorted(set(notes) - {"summary", "runs"})
    if unknown:
        ap.error(f"--notes: unknown key(s) {', '.join(unknown)}; the shape is {{summary, runs: {{label: why}}}}")
    # Every report opens with a TL;DR (owner, 2026-12-22), so one without it is not written.
    tldr = notes.get("summary")
    tldr = [tldr] if isinstance(tldr, str) else tldr
    if not isinstance(tldr, list) or not tldr or not all(isinstance(p, str) and p.strip() for p in tldr):
        ap.error('--notes: "summary" is required, a string or a list of points: it is the TL;DR at the top of the page')
    run_notes = notes.get("runs", {})

    if not a.runs and not a.gate and not a.soak:
        sys.exit("give LABEL=RUN_DIR arguments, --gate GATE_JSON or --soak DIR")
    entries = (gate_entries(a.gate) if a.gate else []) + [dir_entry(spec) for spec in a.runs]

    rows, sections, verdicts = [], [], []
    for label, d, run, verdict, gate_reason, bag_dir, video, ev_notes, collisions in entries:
        verdicts.append(verdict)
        bag = read_bag(bag_dir) if bag_dir else None
        shots, vdur = frames(video)
        auto = (f"The gate's check says: {gate_reason}." if gate_reason
                else "The gate's check passes: every waypoint reached within the accept radius."
                if verdict == "PASS" else "")
        why = run_notes.get(label)
        rows.append(f'<tr><td>{esc(label)}</td><td><span class="badge {verdict}">{verdict}</span></td>'
                    f'<td>{esc(run.get("waypoints_reached", "?"))}/{esc(run.get("waypoints_total", "?"))}</td>'
                    f'<td>{esc(run.get("wall_seconds", "?"))} s</td><td>{esc(gate_reason or "—")}</td></tr>')
        tiles = [("waypoints", f'{run.get("waypoints_reached", "?")}/{run.get("waypoints_total", "?")}'),
                 ("wall time", f'{run.get("wall_seconds", "?")} s'),
                 ("max pose split", f'{run.get("max_pose_split_m", "?")} m'),
                 ("seed", run.get("seed", "?")),
                 ("collisions", collisions)]
        if bag and bag.get("pts"):
            tiles.append(("end height (PX4)", f'{bag["pts"][-1][1]:+.2f} m'))
        if run.get("world_cvars"):
            tiles.append(("world_cvars", ", ".join(f"{k}={v}" for k, v in run["world_cvars"].items())))
        warns = px4_warnings(d)
        sec = [f'<section class="run {verdict}" id="{esc(label)}">',
               f'<h2 style="margin-top:0">{esc(label)} &nbsp;<span class="badge {verdict}">{verdict}</span></h2>',
               f'<div class="why {verdict}"><b>WHY IT {"PASSED" if verdict == "PASS" else "IS " + verdict}</b>'
               f'{esc(why) if why else esc(auto) + " <em>(no tester note: the runner says what ended the run, not why)</em>"}</div>',
               '<div class="tiles">' + "".join(f'<div class="tile"><div class="k">{esc(k)}</div><div class="v">{esc(v)}</div></div>' for k, v in tiles) + "</div>",
               "<h3>Where the mission ended</h3>", state_diagram(run, verdict),
               "<h3>PX4's estimated height above take-off</h3>", altitude_svg(bag),
               f'<h3>Chase camera</h3>']
        if shots:
            sec.append('<div class="frames">' + "".join(
                f'<figure><img class="zoomable" tabindex="0" src="{src}" data-caption="{esc(label)} &middot; {verdict} &middot; chase frame {t:.0f} / {vdur:.0f} s" '
                f'alt="{esc(label)}: chase frame at {t:.0f} s of {vdur:.0f} s"><figcaption>{t:.0f} / {vdur:.0f} s</figcaption></figure>'
                for t, src in shots) + "</div>")
            sec.append('<p class="muted">The recorder stores frames, not wall time, so the video is shorter than the flight.</p>')
        else:
            sec.append('<p class="muted">No chase video in this run directory.</p>')
        if warns:
            sec.append("<h3>PX4 warnings and errors, whole log</h3><p class=\"muted\">Every unique message with its count. "
                       "\"Preflight Fail\" lines before the sensors arrive are normal; endless <code>poll timeout</code>s after "
                       "\"Enabling lockstep mode\" are the lockstep stall.</p><ul class=\"warn\">"
                       + "".join(f"<li>{esc(w)}{f' &times;{n}' if n > 1 else ''}</li>" for w, n in warns) + "</ul>")
        elif warns is None:
            sec.append('<p class="muted">No px4.log in the run directory (copy it with <code>docker logs -t sim-px4</code> before teardown).</p>')
        if bag and bag.get("error"):
            sec.append(f'<p class="muted">Bag not read: {esc(bag["error"])}</p>')
        for n in ev_notes:
            sec.append(f'<p class="muted">{esc(n)}</p>')
        sec.append(f'<p class="muted">Evidence: <code>{esc(d)}</code></p></section>')
        sections.append("".join(sec))

    soak = ""
    for d in a.soak:
        name = os.path.basename(os.path.abspath(d))
        section, soak_verdicts = soak_html(os.path.abspath(d), a.compare, run_notes.get(name, "no tester note"))
        soak += section
        verdicts += soak_verdicts
    tally = ", ".join(f"{verdicts.count(v)} {v}" for v in ("PASS", "FAIL", "VOID") if verdicts.count(v))
    used = {e[0] for e in entries} | {os.path.basename(os.path.abspath(d)) for d in a.soak}
    for label in sorted(set(run_notes) - used):
        print(f"flight_report: WARNING: the note for '{label}' matches no run and is not shown", file=sys.stderr)
    summary = esc(tldr[0]) if len(tldr) == 1 else "<ul>" + "".join(f"<li>{esc(p)}</li>" for p in tldr) + "</ul>"
    table = ("" if not rows else '<div class="tw"><table><thead><tr><th>Run</th><th>Verdict</th><th>Waypoints</th>'
             f"<th>Wall</th><th>Gate's reason</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>")
    page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"><title>{esc(a.title)}</title>
<meta name="claude:viewport-fit-sides" content="cover">
<style>{CSS}</style></head><body><div class="wrap">
<span class="eyebrow">Test report &middot; {dt.datetime.now(dt.timezone.utc):%Y-%m-%d %H:%M} UTC &middot; {esc(tally)}</span>
<h1>{esc(a.title)}</h1><p>{esc(a.purpose)}</p>
<div class="why {"FAIL" if "FAIL" in verdicts else "VOID" if "VOID" in verdicts else "PASS"}"><b>TL;DR</b>{summary}</div>
{table}
{soak}
{''.join(sections)}
<footer>Generated by <code>scripts/flight_report.py</code>. A FAIL is the stack's fault; a VOID is the environment's or
the instrument's and is not a flight result. Click a frame to view it full screen.</footer></div>
{LIGHTBOX}</body></html>"""
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    open(a.out, "w").write(page)
    print(f"report: {a.out}  ({tally}, {os.path.getsize(a.out) // 1024} KB)")


if __name__ == "__main__":
    main()
