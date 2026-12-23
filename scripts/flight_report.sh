#!/usr/bin/env bash
# Run scripts/flight_report.py inside the drone-sim/ros2 image, which has the ROS 2 bag reader and
# ffmpeg. The repo is mounted at its own path, so run directories and --out read the same inside.
# Light work (one bag read, a few ffmpeg seeks): no carbonite turn needed.
#   ./scripts/flight_report.sh --title T --purpose P --notes n.json --out out/reports/x.html LABEL=DIR ...
#   ./scripts/flight_report.sh --title T --purpose P --notes n.json --out out/reports/x.html --gate out/G/X-gate.json
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
# out/ is usually a symlink to the archive drive (bench.md): mount where it really points, too.
OUT_REAL=$(readlink -f "$REPO/out")
EXTRA=(); [ "$OUT_REAL" != "$REPO/out" ] && EXTRA=(-v "$OUT_REAL:$OUT_REAL")

# EVERY PATH ARGUMENT IS MADE ABSOLUTE, AND ITS DIRECTORY MOUNTED. The container starts in the
# repo and sees nothing else, so a path elsewhere, or relative to the caller's directory, was read
# as missing -- or, for --out, written into the container and lost while the run reported success.
#                                                        (stress test 2026-12-22; review, PR 73)
abs() {  # abs PATH -> sets ABS, and mounts its directory if the container would not see it
  local dir
  if [ -d "$1" ]; then dir=$(cd "$1" && pwd); ABS="$dir"
  else
    dir=$(cd "$(dirname "$1")" 2>/dev/null && pwd) \
      || { echo "flight_report: no such directory: $(dirname "$1")" >&2; exit 2; }
    ABS="$dir/$(basename "$1")"
  fi
  case "$dir/" in "$REPO"/*|"$OUT_REAL"/*) return ;; esac
  case " ${EXTRA[*]-} " in *" $dir:$dir "*) ;; *) EXTRA+=(-v "$dir:$dir") ;; esac
}
ARGS=(); prev=""
for arg in "$@"; do
  opt=""; val="$arg"
  case "$prev" in
    --out|--gate|--notes|--soak) opt="$prev" ;;
    --compare) opt=compare; val="${arg#*=}"; prev="" ;;
    --title|--purpose) ARGS+=("$arg"); prev=""; continue ;;
    *) case "$arg" in
         --out=*|--gate=*|--notes=*|--soak=*) opt="${arg%%=*}"; val="${arg#*=}" ;;
         --compare=*=*) opt=compare; val="${arg#*=}"; val="${val#*=}"; abs "$val"
                        ARGS+=("${arg%"$val"}$ABS"); continue ;;
         --*=*) ARGS+=("$arg"); continue ;;
         -*) ARGS+=("$arg"); prev="$arg"; continue ;;
         *=*) opt=run; val="${arg#*=}" ;;
       esac ;;
  esac
  [ "$opt" = --out ] && mkdir -p "$(dirname "$val")"
  [ -n "$opt" ] && abs "$val" || ABS="$val"
  # `--out X` keeps its two words; `--out=X` and `LABEL=X` keep their prefix.
  if [ -n "$prev" ] || [ -z "$opt" ]; then ARGS+=("$ABS"); else ARGS+=("${arg%%=*}=$ABS"); fi
  prev=""
done
exec docker run --rm --user "$(id -u):$(id -g)" -v "$REPO:$REPO" ${EXTRA[@]+"${EXTRA[@]}"} -w "$REPO" --entrypoint bash \
  drone-sim/ros2:v1.16.0 -c 'source /opt/ros/jazzy/setup.bash; source /ros2_ws/install/setup.bash; exec python3 scripts/flight_report.py "$@"' _ "${ARGS[@]}"
