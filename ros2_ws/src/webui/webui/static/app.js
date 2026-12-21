/* drone-sim hand-flying interface — the browser half.                          (SIM-45)
 *
 * Everything here is ROS 2 through rosbridge, plus two <img> tags pointed at
 * web_video_server. There is no application server: the page is served by
 * `python3 -m http.server` out of this directory and speaks to the graph directly.
 *
 * WHAT THIS PAGE IS ALLOWED TO DO. rosbridge is launched with
 * topics_pub_glob = ['/mission/command'], enforced in
 * rosbridge_library/capabilities/publish.py before the topic registration is created. So the
 * publish below is the only write that exists, and a mistake here cannot reach
 * /fmu/in/vehicle_command. That is a property of the launch file, not of this script's good
 * behaviour — see webui.launch.py.
 *
 * WHY EVERY READ IS DEFENSIVE. px4_msgs field names are branch-matched to PX4 v1.16.0 and
 * have moved between releases (vehicle_status vs vehicle_status_v1 is one this repo already
 * carries). A field that is absent must render as an em dash beside its topic name, never as
 * 0.00 — a plausible zero on a survey tool is how you fly into something.
 */
'use strict';

const PORTS = { rosbridge: 9090, video: 8181 };
const HOST = window.location.hostname || '127.0.0.1';

// Subscriptions are throttled server-side. /fmu/out/sensor_combined runs near 300 Hz and
// vehicle_local_position well above what an eye can read; pushing either at full rate down a
// websocket to a browser buys nothing and competes with the renderer for CPU.
const THROTTLE_MS = 100;   // 10 Hz, which is faster than anyone can act on

// --- joystick tuning, declared HERE and not beside the joystick code -------------- (SIM-51)
//
// These are read by stepLabel(), which runs as a top-level statement in the movement section
// ABOVE the joystick section. A `const` is in its temporal dead zone until its own line runs,
// so leaving them next to their code threw a ReferenceError at load, aborted the rest of the
// script, and left `joy` null -- the visible symptom being a toggle that did nothing. Second
// time this exact shape has bitten; constants that nothing depends on belong at the top.
const JOY_TICK_HZ = 5;
// THE STEP SLIDER SETS THE SPEED, and the cap keeps it trackable. One control for "how much
// movement per unit of input": metres per press for the D-pad, metres per second for a fully
// deflected stick.
//
// But the slider is not the last word. step_max_m goes to 20 m, and 20 m per tick at 5 Hz is
// 100 m/s of commanded target movement against an aircraft that tops out at MPC_XY_VEL_MAX =
// 12 m/s -- the SIM-50 runaway with a different input device. So the rate is min(slider, cap).
const JOY_RATE_CAP_MS = 8.0;                 // metres/second, full deflection, hard ceiling
const JOY_MAX_YAW_DEG_S = 45;
const JOY_DEADZONE = 0.15;                   // a resting finger must not drift the aircraft
const JOY_KEY = 'drone-sim.joysticks';

const el = (id) => document.getElementById(id);
const fmt = (v, digits = 2, unit = '') =>
  (v === undefined || v === null || !isFinite(v)) ? null : v.toFixed(digits) + unit;

// COMPOSE MULTI-PART VALUES THROUGH THIS, never through a bare template literal.
//
// `${fmt(a)} / ${fmt(b)}` interpolates a null as the STRING "null", so a missing component
// rendered as `1.0 / null / 2.0` -- and because that is a non-null string, put() treated it as
// a measurement and did not mark it stale. That breaks this file's own rule at the top: a
// field that did not arrive must read as an em dash, never as a plausible value. (review)
const join = (parts, sep = ' / ') =>
  parts.some((p) => p === null || p === undefined) ? null : parts.join(sep);

/** Write a value, or mark the field as never-arrived. Never prints a plausible zero. */
function put(id, value) {
  const node = el(id);
  if (!node) return;
  if (value === null || value === undefined) {
    node.textContent = '—';
    node.classList.add('stale');
  } else {
    node.textContent = value;
    node.classList.remove('stale');
  }
}

/* ------------------------------------------------------------------ connection */

const ros = new ROSLIB.Ros({ url: `ws://${HOST}:${PORTS.rosbridge}` });
let connected = false;
// PX4's arming state from vehicle_status_v1; null until it reports, and again after a
// disconnect, so a reconnect never acts on the old value.        (SIM-58, PR 69 review)
let px4Armed = null;
const ARMING_STATE_ARMED = 2;   // px4_msgs VehicleStatus.ARMING_STATE_ARMED

function setLink(up, text) {
  connected = up;
  if (!up) px4Armed = null;
  const node = el('link');
  node.textContent = 'rosbridge: ' + text;
  node.className = 'link ' + (up ? 'link-up' : 'link-down');
  refreshButtons();
}

ros.on('connection', () => { setLink(true, `connected ${HOST}:${PORTS.rosbridge}`); say('connected'); });
ros.on('close', () => { setLink(false, 'disconnected'); say('rosbridge closed — is the webui still running in sim-webui?'); });
ros.on('error', () => setLink(false, 'error'));

function say(text, refused) {
  const line = document.createElement('div');
  if (refused) line.className = 'refused';
  line.textContent = new Date().toLocaleTimeString() + '  ' + text;
  const log = el('log');
  log.prepend(line);
  while (log.childElementCount > 8) log.lastElementChild.remove();
}

/* ---------------------------------------------------------------------- cameras */

/* web_video_server's `ros_compressed` streamer serves a CompressedImage topic with NO
 * transcode — it forwards the JPEG bytes the publisher already produced. Both cameras here
 * are already JPEG (the chase camera encodes in ffmpeg; airsim_node's come from
 * compressed_image_transport, measured at 15–17 Hz), so nothing re-encodes anywhere and the
 * renderer's GPU is left alone.
 *
 * The topic parameter is the image_transport BASE name; the streamer appends /compressed. */
function stream(topic) {
  // THE SLASHES MUST NOT BE PERCENT-ENCODED.
  //
  // web_video_server does NOT url-decode the `topic` query parameter -- it passes the raw
  // string to the ROS name validator, which rejects `%`:
  //
  //   Invalid topic name: topic name must not contain characters other than alphanumerics,
  //   '_', '~', '{', or '}':  '%2Fchase%2Fimage'
  //
  // A plain `encodeURIComponent(topic)` therefore breaks every camera, and it breaks them
  // QUIETLY: the server still answers HTTP 200, writes the multipart boundary, and closes.
  // The browser sees a 22-byte 200 and an <img> that never decodes, so the page shows an
  // empty pane -- indistinguishable from "no camera is publishing". Measured: 22 bytes from
  // the page against 100 frames / 10 s from curl on the same topic, which is what finally
  // separated the two.
  //
  // Slashes are legal in a query VALUE (RFC 3986 §3.4), so leaving them raw is correct rather
  // than a workaround. Everything else is still encoded, so a topic containing a space or a
  // `&` cannot break out of the parameter.
  const t = encodeURIComponent(topic).replace(/%2F/g, "/");
  return `http://${HOST}:${PORTS.video}/stream?topic=${t}&type=ros_compressed`;
}

function mountCamera(imgId, fbId, topic) {
  const img = el(imgId), fb = el(fbId);

  // POLL naturalWidth; DO NOT rely on the `load` event.
  //
  // A `multipart/x-mixed-replace` response never finishes, and the `load` event's timing for
  // one is not something browsers agree on -- Chrome 124 headless never fired it here, so the
  // pane stayed `display:none` and showed the "no stream" fallback while frames were arriving
  // perfectly well underneath (measured: 10 fps, correct multipart framing, JPEG decodable by
  // hand). Gating the reveal on an event that may never come is the bug; `naturalWidth`
  // becomes non-zero as soon as a frame is decoded, which is the thing actually being waited
  // for.
  //
  // `error` is still worth listening to -- it fires on a refused connection, which is the
  // "web_video_server is not running" case and is worth distinguishing from "no frames yet".
  let live = false;
  const check = () => {
    const ok = img.naturalWidth > 0;
    if (ok !== live) {
      live = ok;
      img.classList.toggle('live', ok);
      fb.classList.toggle('hidden', ok);
    }
  };
  img.onerror = () => { live = false; img.classList.remove('live'); fb.classList.remove('hidden'); };
  img.src = stream(topic);
  setInterval(check, 500);
  check();
}

/* ------------------------------------------------------------------ spotlight (SIM-49) */

// Which view is large. Changed by clicking a thumbnail or pressing 1/2/3.
//
// THE SWAP IS PURELY A CLASS CHANGE. Nothing here touches `src` and nothing moves an element
// in the DOM: both would tear down the multipart stream and re-open it, so the view you just
// asked to see would go blank for about a second. CSS grid places whichever figure carries
// `.spot`; the other two fall into the sidebar in DOM order.
// Declared HERE, not in the joystick section below, because setSpotlight() and
// refreshButtons() both run during page load and would otherwise touch a `const` in its
// temporal dead zone -- which throws even through `typeof`, taking the whole page with
// it. Assigned once the element is built.                                (SIM-51)
let joy = null;

const CAMS = ['chase', 'drone', 'depth'];
const SPOT_KEY = 'drone-sim.spotlight';

function setSpotlight(cam) {
  if (!CAMS.includes(cam)) return;
  const views = el('views');
  views.dataset.spot = cam;
  for (const fig of views.querySelectorAll('figure[data-cam]')) {
    const isSpot = fig.dataset.cam === cam;
    fig.classList.toggle('spot', isSpot);
    fig.classList.toggle('thumb', !isSpot);
    // A thumbnail is a control; the spotlight is not. Screen readers and keyboard users get
    // the same distinction the cursor already makes.
    fig.setAttribute('role', isSpot ? 'img' : 'button');
    fig.setAttribute('aria-label', isSpot ? `${cam} camera, shown large`
                                          : `show the ${cam} camera large`);
  }
  // Remembered per browser, so an operator who prefers the depth view does not re-pick it on
  // every reload. Wrapped because a private window or blocked site data throws on access.
  try { localStorage.setItem(SPOT_KEY, cam); } catch (e) { /* not important enough to fail */ }
  // MOVED, not duplicated: one overlay to keep in step, and it is a plain div rather than a
  // stream, so relocating it costs nothing.                                      (SIM-51)
  const spot = views.querySelector('figure.spot');
  // Into the .viewport, not the figure: the overlay must cover the picture and nothing
  // else, and the figure's overflow:hidden would clip anything hanging past it.
  const vp = spot && spot.querySelector('.viewport');
  if (vp && joy) vp.appendChild(joy);
}

for (const fig of document.querySelectorAll('#views figure[data-cam]')) {
  fig.addEventListener('click', () => setSpotlight(fig.dataset.cam));
  fig.addEventListener('keydown', (ev) => {
    if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); setSpotlight(fig.dataset.cam); }
  });
}

// 1 / 2 / 3. Deliberately not letters: W A S D, R F and Q E already fly the aircraft, and a
// mis-hit there moves it rather than changing a layout.
window.addEventListener('keydown', (ev) => {
  if (ev.target.tagName === 'INPUT' || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  const i = ['1', '2', '3'].indexOf(ev.key);
  if (i >= 0) { ev.preventDefault(); setSpotlight(CAMS[i]); }
});

let remembered = null;
try { remembered = localStorage.getItem(SPOT_KEY); } catch (e) { /* fine */ }
setSpotlight(CAMS.includes(remembered) ? remembered : 'chase');

mountCamera('cam-chase', 'fb-chase', '/chase/image');
mountCamera('cam-drone', 'fb-drone', '/airsim_node/PX4/front_center_Scene/image');
mountCamera('cam-depth', 'fb-depth', '/depth_view/image');

// THE LEGEND IS DRAWN FROM THE NODE, not hard-coded. depth_view publishes [near, far] latched
// on /depth_view/range, so a scale can never mislabel a colour map launched with a different
// far_m -- a legend that is confidently wrong is worse than none.
subscribe('/depth_view/range', 'std_msgs/msg/Float32MultiArray', (m) => {
  const [near, far] = m.data || [];
  if (!isFinite(near) || !isFinite(far) || far <= near) return;
  const marks = el('depth-marks');
  const n = marks.children.length;
  for (let i = 0; i < n; i++) {
    marks.children[i].textContent = (near + (far - near) * i / (n - 1)).toFixed(1);
  }
  marks.lastElementChild.textContent += ' m';
});

/* ------------------------------------------------------------------- telemetry */

function subscribe(name, messageType, handler) {
  const topic = new ROSLIB.Topic({
    ros, name, messageType,
    throttle_rate: THROTTLE_MS,
    queue_length: 1,     // newest wins; a queue of stale telemetry is worse than none
  });
  topic.subscribe((msg) => { try { handler(msg); } catch (e) { console.error(name, e); } });
  return topic;
}

subscribe('/fmu/out/vehicle_local_position', 'px4_msgs/msg/VehicleLocalPosition', (m) => {
  // z is NED and DOWN-POSITIVE. This is the single derived value on the page, and it is
  // labelled; conventions §3 keeps the real NED->ENU conversion in control/frames.py alone.
  // Straight through put(), so a missing z gets the em dash AND the stale style,
  // rather than an em dash that looks like a live reading.
  put('t-alt', fmt(-m.z, 2));
  put('t-x', fmt(m.x, 2, ' m'));
  put('t-y', fmt(m.y, 2, ' m'));
  put('t-z', fmt(m.z, 2, ' m'));
  put('t-hdg', fmt(m.heading * 180 / Math.PI, 1, '°'));
  put('t-valid', `xy ${m.xy_valid ? 'ok' : 'NO'} · z ${m.z_valid ? 'ok' : 'NO'}`);
  // PX4 is NED (x north, y east); home and the fence are ENU (x east, y north).
  updateFence(m.y, m.x);

  const ground = Math.hypot(m.vx, m.vy);
  put('t-gspd', fmt(ground, 2, ' m/s'));
  put('t-vspd', fmt(-m.vz, 2, ' m/s'));      // + = climbing, same sign convention as t-alt
  put('t-vel', join([fmt(m.vx, 1), fmt(m.vy, 1), fmt(m.vz, 1)]));
});

subscribe('/fmu/out/vehicle_global_position', 'px4_msgs/msg/VehicleGlobalPosition', (m) => {
  put('t-lat', fmt(m.lat, 7, '°'));
  put('t-lon', fmt(m.lon, 7, '°'));
  put('t-amsl', fmt(m.alt, 2, ' m'));
});

// GPS FIX QUALITY comes from the raw sensor, not the fused global position — a fused
// solution keeps reporting a position after the fix degrades, which is exactly the condition
// a site survey needs to see.
const FIX = { 0: 'none', 1: 'none', 2: '2D', 3: '3D', 4: 'RTCM', 5: 'RTK float', 6: 'RTK fixed' };
// THE TOPIC IS `vehicle_gps_position`, NOT `sensor_gps`. `SensorGps` is the message TYPE;
// PX4 v1.16's uXRCE-DDS bridge advertises it under `/fmu/out/vehicle_gps_position`. The first
// cut used the type name as the topic name, and the page simply showed em dashes for fix and
// satellites -- which is the designed behaviour for a field that never arrives, and is how
// this was caught rather than shipped. Verified against `ros2 topic list` on a live stack.
subscribe('/fmu/out/vehicle_gps_position', 'px4_msgs/msg/SensorGps', (m) => {
  put('t-fix', `${FIX[m.fix_type] ?? m.fix_type} (${m.fix_type})`);
  put('t-sats', m.satellites_used ?? null);
  // The raw sensor carries its own position, so show it rather than the fused one when the
  // two disagree -- a fused solution keeps reporting after the fix degrades, which is exactly
  // what a site survey needs to be able to see.
  put('t-eph', fmt(m.eph, 2, ' m'));
});

subscribe('/fmu/out/vehicle_attitude', 'px4_msgs/msg/VehicleAttitude', (m) => {
  // PX4 orders the quaternion w,x,y,z — NOT the x,y,z,w that ROS geometry_msgs uses. Getting
  // this backwards yields angles that look plausible and are wrong, which is the worst kind.
  const [w, x, y, z] = m.q;
  const roll = Math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y));
  const sinp = 2 * (w * y - z * x);
  const pitch = Math.abs(sinp) >= 1 ? Math.sign(sinp) * Math.PI / 2 : Math.asin(sinp);
  const yaw = Math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z));
  const deg = (r) => fmt(r * 180 / Math.PI, 1, '°');
  put('t-roll', deg(roll));
  put('t-pitch', deg(pitch));
  put('t-yaw', deg(yaw));
});

subscribe('/fmu/out/sensor_combined', 'px4_msgs/msg/SensorCombined', (m) => {
  const g = m.gyro_rad, a = m.accelerometer_m_s2;
  put('t-gyro', g ? join(g.map((v) => fmt(v, 2))) : null);
  put('t-accel', a ? join(a.map((v) => fmt(v, 2))) : null);
});

const NAV = {
  0: 'MANUAL', 2: 'POSCTL', 3: 'AUTO.MISSION', 4: 'AUTO.LOITER', 5: 'AUTO.RTL',
  14: 'OFFBOARD', 17: 'AUTO.TAKEOFF', 18: 'AUTO.LAND',
};
subscribe('/fmu/out/vehicle_status_v1', 'px4_msgs/msg/VehicleStatus', (m) => {
  put('t-armed', m.arming_state === ARMING_STATE_ARMED ? 'ARMED' : 'disarmed');
  // TAKE OFF also waits on PX4's own arming state. The controller now holds FAILED until
  // PX4 disarms, and this is the page's half of the same rule.               (SIM-58)
  px4Armed = m.arming_state === ARMING_STATE_ARMED;
  refreshButtons();
  put('t-nav', `${NAV[m.nav_state] ?? 'state ' + m.nav_state} (${m.nav_state})`);
});

subscribe('/fmu/out/vehicle_land_detected', 'px4_msgs/msg/VehicleLandDetected', (m) => {
  put('t-landed', m.landed ? 'on ground' : (m.ground_contact ? 'ground contact' : 'in air'));
});

subscribe('/fmu/out/battery_status', 'px4_msgs/msg/BatteryStatus', (m) => {
  const pct = (m.remaining === undefined || m.remaining < 0) ? null : fmt(m.remaining * 100, 0, '%');
  const v = fmt(m.voltage_v, 1, ' V');
  put('t-batt', pct && v ? `${pct} · ${v}` : (pct ?? v));
});

/* ------------------------------------------------------------------- the buttons */

// Mirrors control/manual_policy.py. The authoritative copy is in the node — a command
// refused there is logged and dropped, and the reason reaches this page over /rosout. This
// table only decides which buttons look pressable, so drifting from the node makes a button
// look wrong, never makes the aircraft do the wrong thing.
const ALLOWED = {
  takeoff: new Set(['idle']),
  // ...and from a held failure, so the operator can always bring the aircraft down (SIM-58).
  land: new Set(['hover', 'takeoff', 'stream_setpoints', 'request_offboard', 'arm', 'failed']),
  hold: new Set(['hover']),
  move: new Set(['hover']),
  limits: new Set(['idle', 'hover']),
};
const STATE_NAMES = {
  0: 'wait_for_fcu', 1: 'stream_setpoints', 2: 'request_offboard', 3: 'arm', 4: 'takeoff',
  5: 'waypoints', 6: 'land', 7: 'done', 8: 'failed', 9: 'idle', 10: 'hover',
};

let flightState = null;

const commandTopic = new ROSLIB.Topic({
  ros, name: '/mission/command', messageType: 'drone_interfaces/msg/MissionCommand',
});

function send(command) {
  const alt = parseFloat(el('alt').value);
  commandTopic.publish(new ROSLIB.Message({
    header: { stamp: { sec: 0, nanosec: 0 }, frame_id: 'map' },
    command,
    // 0 means "use the node's takeoff_altitude parameter" (MissionCommand.msg), which is
    // also the right answer for a blank or nonsensical box.
    altitude_m: (command === 'takeoff' && isFinite(alt) && alt > 0) ? alt : 0.0,
  }));
  say(`sent ${command}${command === 'takeoff' ? ` to ${alt} m` : ''}`);
}

el('btn-takeoff').onclick = () => {
  // The one confirmation on the page, and only on the command that arms. LAND and HOLD
  // reduce energy; putting a dialog in front of LAND would be actively dangerous.
  if (window.confirm(`Arm and take off to ${el('alt').value} m?`)) send('takeoff');
};
el('btn-land').onclick = () => send('land');
el('btn-hold').onclick = () => send('hold');

function refreshButtons() {
  for (const cmd of ['takeoff', 'land', 'hold']) {
    el('btn-' + cmd).disabled = !connected || !ALLOWED[cmd].has(flightState);
  }
  if (px4Armed !== false) el('btn-takeoff').disabled = true;
  el('btn-takeoff').title = px4Armed === null ? 'waiting for PX4 to report its arming state'
    : px4Armed ? 'PX4 reports the aircraft armed' : '';
  // The whole movement block greys out unless the aircraft is holding station. MOVE is
  // accepted from HOVER only -- this just makes that visible rather than letting an operator
  // press into a refusal.
  // Limits are accepted in idle and hover only; offering the button elsewhere let the page
  // say "sent" for a change the aircraft refused.                             (PR 68 review)
  el('lim-apply').disabled = !connected || !ALLOWED.limits.has(flightState);
  const canMove = connected && ALLOWED.move.has(flightState);
  el('mover').classList.toggle('off', !canMove);
  if (joy) joy.classList.toggle('off', !canMove);
}

/* ------------------------------------------------------------------- movement (SIM-47) */

// DEGREES PER NUDGE is fixed while metres are on a slider, because the two are judged
// differently: distance is read off the world, and a yaw step is a comfort setting nobody
// re-tunes mid-survey.
const YAW_STEP_DEG = 15;

function stepSize() {
  const v = parseFloat(el('step').value);
  return isFinite(v) && v > 0 ? v : 2.0;
}

// The same slider, read as a speed for the sticks -- clamped to what the aircraft can follow.
function joyRate() {
  return Math.min(stepSize(), JOY_RATE_CAP_MS);
}

function stepLabel() {
  const s = stepSize(), r = joyRate();
  const capped = r < s ? ` (stick capped ${r.toFixed(1)})` : '';
  return `${s.toFixed(1)} m/press · ${r.toFixed(1)} m/s · ${YAW_STEP_DEG}°${capped}`;
}

// One place that publishes a MOVE, in METRES and RADIANS. Both the D-pad (whole steps) and
// the joystick (fractions of a step, at a fixed tick) go through it, so there is a single
// answer to "what does the browser send when the aircraft is asked to move".
function sendMove(fwd, left, up, yaw) {
  if (!connected || !ALLOWED.move.has(flightState)) return;
  commandTopic.publish(new ROSLIB.Message({
    header: { stamp: { sec: 0, nanosec: 0 }, frame_id: 'base_link' },
    command: 'move',
    altitude_m: 0.0,
    // Body frame, FLU -- forward / left / up. The node rotates this into ENU with the vehicle's
    // current heading, in frames.flu_to_enu, which is the one place that rotation happens.
    forward_m: fwd, left_m: left, up_m: up, yaw_delta_rad: yaw,
    limit_step_max_m: 0.0, limit_radius_max_m: 0.0,
    limit_alt_min_m: 0.0, limit_alt_max_m: 0.0,
  }));
}

function nudge(d) {
  const m = stepSize();
  sendMove((d.fwd || 0) * m, (d.left || 0) * m, (d.up || 0) * m,
           (d.yaw || 0) * YAW_STEP_DEG * Math.PI / 180);
}

for (const b of document.querySelectorAll('.nudge')) {
  b.addEventListener('click', () => nudge({
    fwd: Number(b.dataset.fwd || 0), left: Number(b.dataset.left || 0),
    up: Number(b.dataset.up || 0), yaw: Number(b.dataset.yaw || 0),
  }));
}

const KEYS = {
  w: {fwd: 1}, s: {fwd: -1}, a: {left: 1}, d: {left: -1},
  r: {up: 1},  f: {up: -1},  q: {yaw: 1},  e: {yaw: -1},
};
window.addEventListener('keydown', (ev) => {
  // Ignore keys typed into the altitude or step inputs -- otherwise setting a take-off
  // altitude of 25 would fly the aircraft sideways on its way through the digits.
  if (ev.target.tagName === 'INPUT' || ev.metaKey || ev.ctrlKey || ev.altKey) return;
  // ONE NUDGE PER PRESS. Browsers auto-repeat a held key, and without this a held W fired
  // MEASURED 10 commands/second -- 20 m/s of commanded target movement against an aircraft
  // that tops out at MPC_XY_VEL_MAX = 12 m/s. The hold point runs away and the vehicle
  // chases it flat out until the key comes up. That is the real runaway path; the radius
  // fence was only ever papering over it.                                       (SIM-50)
  const d = KEYS[ev.key.toLowerCase()];
  // Only flight keys are swallowed. Checking repeat first cancelled EVERY held key, so a
  // held arrow or Page Down scrolled once and stopped.                        (PR 68 review)
  if (!d) return;
  ev.preventDefault();
  if (ev.repeat) return;
  nudge(d);
});

el('step').addEventListener('input', () => {
  el('steplabel').textContent = stepLabel();
  el('stepnote').textContent = `${stepSize().toFixed(1)} m`;
});
// Render it once at load so the label is never a stale default.
el('steplabel').textContent = stepLabel();

subscribe('/mission/status', 'drone_interfaces/msg/MissionStatus', (m) => {
  flightState = STATE_NAMES[m.state] ?? String(m.state);
  el('state').textContent = flightState.replace(/_/g, ' ');
  el('state-detail').textContent = m.failure_reason
    || (m.distance_to_target_m >= 0 ? `${m.distance_to_target_m.toFixed(2)} m to target` : '');
  refreshButtons();
});

/* ----------------------------------------------------------- joysticks (SIM-51) */

// A JOYSTICK IS CONTINUOUS AND /mission/command IS DISCRETE, so a held stick has to emit
// repeated nudges -- which is precisely the shape of the SIM-50 runaway, where the browser's
// key auto-repeat fired 10 commands/second and the hold point outran an aircraft that tops out
// at MPC_XY_VEL_MAX = 12 m/s.
//
// So the rate is bounded BY CONSTRUCTION rather than by whatever the browser does: a fixed
// tick, and a per-tick delta derived from a maximum RATE. At full deflection the hold point
// travels JOY_MAX_RATE_MS, comfortably under what the aircraft can track, so it follows the
// stick instead of chasing a target that has run away.
//
// The node's bounds still apply underneath -- every tick is an ordinary MOVE, so step_max_m,
// the radius and the altitude band clamp it and a clamp raises the same banner.

joy = document.createElement('div');
joy.className = 'joy hidden';
joy.innerHTML = `
  <div class="stick left"  data-stick="left">
    <div class="axes"><b class="n">up</b><b class="s">down</b><b class="w">yaw L</b><b class="e">yaw R</b></div>
    <div class="knob"></div></div>
  <div class="stick right" data-stick="right">
    <div class="axes"><b class="n">fwd</b><b class="s">back</b><b class="w">left</b><b class="e">right</b></div>
    <div class="knob"></div></div>`;

const sticks = new Map();   // element -> {x, y} deflection in [-1, 1]

for (const el_ of joy.querySelectorAll('.stick')) {
  const knob = el_.querySelector('.knob');
  sticks.set(el_, { x: 0, y: 0 });
  const radius = () => el_.clientWidth / 2 - 23;

  const move = (ev) => {
    const r = el_.getBoundingClientRect();
    let dx = (ev.clientX - (r.left + r.width / 2)) / radius();
    let dy = (ev.clientY - (r.top + r.height / 2)) / radius();
    const mag = Math.hypot(dx, dy);
    if (mag > 1) { dx /= mag; dy /= mag; }          // clamp to the circle, keep the direction
    sticks.set(el_, { x: dx, y: dy });
    knob.style.transform = `translate(${dx * radius()}px, ${dy * radius()}px)`;
  };
  const release = (ev) => {
    if (ev && ev.pointerId !== undefined) { try { el_.releasePointerCapture(ev.pointerId); } catch (e) {} }
    el_.classList.remove('dragging');
    sticks.set(el_, { x: 0, y: 0 });
    knob.style.transform = '';                       // springs back
  };
  el_.addEventListener('pointerdown', (ev) => {
    ev.preventDefault();
    el_.setPointerCapture(ev.pointerId);              // keep tracking outside the circle
    el_.classList.add('dragging');
    move(ev);
  });
  el_.addEventListener('pointermove', (ev) => { if (el_.classList.contains('dragging')) move(ev); });
  for (const e of ['pointerup', 'pointercancel', 'lostpointercapture']) {
    el_.addEventListener(e, release);
  }
}

const dead = (v) => (Math.abs(v) < JOY_DEADZONE ? 0 : v);

setInterval(() => {
  if (joy.classList.contains('hidden') || !ALLOWED.move.has(flightState)) return;
  let fwd = 0, left = 0, up = 0, yaw = 0;
  for (const [el_, d] of sticks) {
    const kind = el_.dataset.stick;
    // Screen y grows downward; up on the stick must mean up/forward.
    if (kind === 'left') { up = -dead(d.y); yaw = -dead(d.x); }
    else { fwd = -dead(d.y); left = -dead(d.x); }
  }
  if (!fwd && !left && !up && !yaw) return;
  const m = joyRate() / JOY_TICK_HZ;
  const y = (JOY_MAX_YAW_DEG_S / JOY_TICK_HZ) * Math.PI / 180;
  sendMove(fwd * m, left * m, up * m, yaw * y);
}, 1000 / JOY_TICK_HZ);

function setJoysticks(on) {
  joy.classList.toggle('hidden', !on);
  const b = el('joy-toggle');
  b.setAttribute('aria-pressed', String(on));
  b.textContent = on ? 'hide' : 'show';
  try { localStorage.setItem(JOY_KEY, on ? '1' : '0'); } catch (e) { /* fine */ }
}
el('joy-toggle').addEventListener('click',
  () => setJoysticks(el('joy-toggle').getAttribute('aria-pressed') !== 'true'));

// The overlay is built after setSpotlight() has already run, so place it now; every later
// spotlight change moves it again.
const spotNow = el('views').querySelector('figure.spot .viewport');
if (spotNow) spotNow.appendChild(joy);
let joyRemembered = null;
try { joyRemembered = localStorage.getItem(JOY_KEY); } catch (e) { /* fine */ }
setJoysticks(joyRemembered === '1');
refreshButtons();

/* ------------------------------------------------------------ the envelope (SIM-50) */

// These bounds are ERGONOMIC, not the safety boundary. What keeps this safe is the SITL
// interlock in the node that arms and the one-topic publish allowlist -- and this page still
// cannot exceed the ceilings the node was launched with, because the node clamps.
let limits = null;
let home = null;

subscribe('/mission/limits', 'drone_interfaces/msg/MissionLimits', (m) => {
  limits = m;
  home = m.home_valid ? [m.home_x, m.home_y] : null;
  // Only fill the boxes the operator is not currently editing, or typing gets overwritten
  // every time the node republishes.
  const set = (id, v) => { const e = el(id); if (document.activeElement !== e) e.value = v; };
  set('lim-radius', m.radius_max_m.toFixed(0));
  set('lim-step', m.step_max_m.toFixed(1));
  set('lim-altmin', m.alt_min_m.toFixed(0));
  set('lim-altmax', m.alt_max_m.toFixed(0));
  el('fence-ceil').textContent =
    `max ${m.radius_max_ceiling_m.toFixed(0)} m · ${m.alt_max_ceiling_m.toFixed(0)} m ceiling`;
  showClamp(m.last_clamp);
});

// THE BANNER. A clamp used to reach the operator only as a red line in the log strip, and the
// aircraft slid silently along the fence -- the reported symptom was "why can't I move
// forward", not "something stopped me".
function showClamp(text) {
  const el_ = el('clamp');
  if (!text) { el_.classList.add('hidden'); return; }
  el_.textContent = `fence: ${text} — turn, or raise the limit above`;
  el_.classList.remove('hidden');
}

// Distance from the take-off point, so the fence is legible BEFORE it bites.
function updateFence(x_enu, y_enu) {
  if (!limits || !home) return;
  const d = Math.hypot(x_enu - home[0], y_enu - home[1]);
  const r = limits.radius_max_m;
  el('fence-dist').textContent = `${d.toFixed(0)} / ${r.toFixed(0)} m from home`;
  const f = el('fence');
  f.classList.toggle('at', d >= r - 1.0);
  f.classList.toggle('near', d >= r * 0.85 && d < r - 1.0);
}

el('lim-apply').addEventListener('click', () => {
  if (!connected || !ALLOWED.limits.has(flightState)) return;
  const num = (id) => { const v = parseFloat(el(id).value); return isFinite(v) && v > 0 ? v : 0.0; };
  commandTopic.publish(new ROSLIB.Message({
    header: { stamp: { sec: 0, nanosec: 0 }, frame_id: 'map' },
    command: 'limits', altitude_m: 0.0,
    forward_m: 0.0, left_m: 0.0, up_m: 0.0, yaw_delta_rad: 0.0,
    // 0 means "leave this one alone", so a blank box is not a request for zero.
    limit_step_max_m: num('lim-step'),
    limit_radius_max_m: num('lim-radius'),
    limit_alt_min_m: num('lim-altmin'),
    limit_alt_max_m: num('lim-altmax'),
  }));
  // The boxes follow the latched /mission/limits, so what they show after this is what the
  // aircraft accepted, not what was typed.
  say('asked for new limits; the boxes show what the aircraft accepts');
});

/* ------------------------------------------------- simulation & camera rates (SIM-55) */

// -1 means the topic produced nothing in the window, which is NOT 0 Hz and must not look
// like it -- the same rule the rest of this page follows for a value that never arrived.
const NO_DATA = -1;

function badge(id, value, cap) {
  const el_ = el(id);
  if (value === undefined || value === NO_DATA) {
    el_.textContent = 'no stream';
    el_.className = 'hzbadge dead';
    return;
  }
  el_.textContent = `${value.toFixed(1)} Hz`;
  // Well under its cap means something upstream is struggling; at its cap means the cap is
  // simply doing its job, and that should not be dressed up as a fault.
  const slow = cap > 0 && value < cap * 0.7;
  el_.className = 'hzbadge' + (slow ? ' slow' : '');
}

subscribe('/sim/rates', 'drone_interfaces/msg/SimRates', (m) => {
  put('t-rtf', m.realtime_factor === NO_DATA ? null : m.realtime_factor.toFixed(3));
  // A FIXED offset is an epoch difference and harmless -- AirSim's clock sits ~1.5 s behind
  // wall time. Comparing one of its image stamps to wall time therefore reads as 1.4 s of
  // latency that does not exist. The real-time factor above is what reports a sim losing
  // time; this is here so nobody mistakes the offset for lag again.
  put('t-clkoff', m.realtime_factor === NO_DATA ? null : `${m.clock_offset_s.toFixed(2)} s`);
  const show = (id, v, cap) => put(id, v === NO_DATA ? null
    : `${v.toFixed(1)} Hz${cap > 0 ? ` / ${cap.toFixed(0)} cap` : ''}`);
  show('t-hzchase', m.chase_hz, m.chase_cap_hz);
  show('t-hzdrone', m.onboard_hz, 0);
  show('t-hzdepth', m.depth_hz, m.depth_cap_hz);
  badge('hz-chase', m.chase_hz, m.chase_cap_hz);
  badge('hz-drone', m.onboard_hz, 0);
  badge('hz-depth', m.depth_hz, m.depth_cap_hz);
});

subscribe('/mission/result', 'drone_interfaces/msg/MissionResult', (m) => {
  say(`sortie ${m.outcome}${m.failure_reason ? ': ' + m.failure_reason : ''}`,
      m.outcome !== 'success');
});

// The node logs every refusal with its reason. Surfacing them here is the difference between
// "the button did nothing" and "the SITL interlock is not satisfied".
subscribe('/rosout', 'rcl_interfaces/msg/Log', (m) => {
  if (m.level >= 30 && /REFUSED|refused|interlock|ignoring unknown command|move clamped/.test(m.msg)) {
    say(`${m.name}: ${m.msg}`, true);
  }
});

// If /mission/status never arrives, the controller is not in manual mode (or is not running)
// and every button would sit disabled with no explanation.
setTimeout(() => {
  if (flightState === null && connected) {
    say('no /mission/status after 5 s — is offboard_control running with manual:=true? '
        + 'See scripts/web_ui.sh', true);
  }
}, 5000);
