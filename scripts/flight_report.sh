#!/usr/bin/env bash
# Run scripts/flight_report.py inside the drone-sim/ros2 image, which has the ROS 2 bag reader and
# ffmpeg. The repo is mounted at its own path, so run directories and --out read the same inside.
# Light work (one bag read, a few ffmpeg seeks): no carbonite turn needed.
#   ./scripts/flight_report.sh --title T --purpose P --notes n.json --out out/reports/x.html LABEL=DIR ...
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
# out/ is usually a symlink to the archive drive (bench.md): mount where it really points, too.
OUT_REAL=$(readlink -f "$REPO/out")
EXTRA=(); [ "$OUT_REAL" != "$REPO/out" ] && EXTRA=(-v "$OUT_REAL:$OUT_REAL")
exec docker run --rm --user "$(id -u):$(id -g)" -v "$REPO:$REPO" "${EXTRA[@]}" -w "$REPO" --entrypoint bash \
  drone-sim/ros2:v1.16.0 -c 'source /opt/ros/jazzy/setup.bash; source /ros2_ws/install/setup.bash; exec python3 scripts/flight_report.py "$@"' _ "$@"
