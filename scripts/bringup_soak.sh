#!/usr/bin/env bash
# Bring the stack up and tear it down N times, WITHOUT FLYING, and count what froze.   (SIM-67)
#
#   ./scripts/bringup_soak.sh --count 10 --out out/sim67/soak-a [--hold 20] [-- SIM_UP_ARGS...]
#
# Everything after `--` goes to sim_up.sh (--world, --spawn, --cvar ...). Nothing is armed and no
# setpoint is sent. Each bring-up keeps its sim_up, PX4 and Unreal logs, and adds one line to
# <out>/soak.tsv, so a batch cut short still has its results and a later one can continue it.
#
#   OK      bring-up succeeded and the sensor stream was still alive after --hold seconds
#   FROZEN  PX4 logged `simulator_mavlink poll timeout` and never recovered: the lockstep freeze
#   FAILED  bring-up failed some other way; read its logs
#
# Exits 0 only if every bring-up was OK and every teardown verified clean.
set -uo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
COUNT=10; HOLD=20; OUT=""
while [ $# -gt 0 ]; do
  case "$1" in
    --count) COUNT="${2:?}"; shift 2 ;;
    --hold)  HOLD="${2:?}"; shift 2 ;;
    --out)   OUT="${2:?}"; shift 2 ;;
    --)      shift; break ;;
    -h|--help) sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "bringup_soak: unknown option $1 (sim_up.sh options go after --)" >&2; exit 2 ;;
  esac
done
[ -n "$OUT" ] || { echo "bringup_soak: --out DIR is required" >&2; exit 2; }
mkdir -p "$OUT"; TSV="$OUT/soak.tsv"
[ -f "$TSV" ] || printf 'n\tresult\tup_s\tpoll_timeouts\tlockstep_enabled\tlockstep_resets\tdown_rc\n' > "$TSV"
first=$(wc -l < "$TSV"); bad=0
trap 'echo "interrupted: tearing down"; "$REPO/scripts/sim_up.sh" --down; exit 130' INT TERM

count() { grep -c -- "$1" "$2" 2>/dev/null || true; }

for ((n = first; n < first + COUNT; n++)); do
  L="$OUT/$(printf %03d "$n")"
  t0=$(date +%s); "$REPO/scripts/sim_up.sh" "$@" > "$L-up.log" 2>&1; rc=$?; up=$(( $(date +%s) - t0 ))
  # Alive means PX4 is not timing out NOW. Its log counts every timeout, including one that
  # recovered, so the verdict reads the hold window only.
  sleep "$HOLD"
  recent=$(docker logs --since "${HOLD}s" sim-px4 2>&1 | grep -c 'poll timeout')
  docker logs -t sim-px4 > "$L-px4.log" 2>&1; docker logs -t sim-unreal > "$L-unreal.log" 2>&1
  # One still of the world, when --display gave us a screen: the report shows what came up.
  docker exec sim-unreal bash -lc "ffmpeg -loglevel error -f x11grab -video_size 1920x1080 -i :${DISPLAY_NUM:-77} \
    -frames:v 1 -vf scale=960:-1 -q:v 5 -f mjpeg -" > "$L-frame.jpg" 2>/dev/null || true
  [ -s "$L-frame.jpg" ] || rm -f "$L-frame.jpg"
  if [ "$recent" -gt 0 ]; then result=FROZEN
  elif [ "$rc" -ne 0 ]; then result=FAILED
  else result=OK; fi
  "$REPO/scripts/sim_up.sh" --down > "$L-down.log" 2>&1; drc=$?
  [ "$result" = OK ] && [ "$drc" -eq 0 ] || bad=$((bad + 1))
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$n" "$result" "$up" "$(count 'poll timeout' "$L-px4.log")" \
    "$(count 'Enabling lockstep' "$L-unreal.log")" "$(count 'resetting lock step' "$L-unreal.log")" "$drc" | tee -a "$TSV"
  [ "$drc" -eq 0 ] || { echo "teardown was not clean -- stopping"; break; }
done
[ "$bad" -eq 0 ]
