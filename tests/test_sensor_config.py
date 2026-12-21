"""A scenario must not ask for a sensor the settings file does not provide.        (SIM-57)

Off-target: reads YAML and JSON, starts nothing.

Disabling the GPU-LiDAR in `sim/ue5/settings.json` is a real speed-up (it was three of the six
scene renders per frame) and a real way to break a flight: `run_scenario.py` waits on the topics
a scenario's `sensors:` list names, so a scenario asking for `lidar` against a settings file
without one now fails its preflight. That failure is loud and early, which is right -- but the
mismatch should be caught here, at edit time, and not by burning a bring-up.
"""
import json
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
SETTINGS = json.loads((REPO / "sim/ue5/settings.json").read_text())
VEHICLE = SETTINGS["Vehicles"]["PX4"]

# Scenario sensor name -> what has to be true of settings.json for its topics to appear.
# `odometry` is derived from vehicle state and needs no sensor entry.
SENSOR_KEY = {"lidar": "gpulidar", "imu": "imu", "gps": "gps", "magnetometer": "magnetometer"}
IMAGE_TYPE = {"rgb": 0, "depth": 1}

# Scenarios that deliberately need a settings file OTHER than the committed default. They are
# sensor surveys -- surveying the LiDAR is the point of them -- so they are run with
# `--settings`. Listed explicitly so that a NEW scenario declaring `lidar` fails this test
# rather than joining a silent exemption.
NEEDS_NON_DEFAULT_SETTINGS = {"citysample-sensors", "blocks-sensors"}


def enabled_sensors():
    return {k for k, v in (VEHICLE.get("Sensors") or {}).items() if v.get("Enabled")}


def captured_image_types():
    out = set()
    for cam in (VEHICLE.get("Cameras") or {}).values():
        for cap in cam.get("CaptureSettings", []):
            out.add(cap.get("ImageType"))
    return out


def scenarios():
    for path in sorted((REPO / "scenarios").glob("*.yaml")):
        data = yaml.safe_load(path.read_text()) or {}
        names = data.get("sensors") or []
        if isinstance(names, str):          # `sensors: depth` is legal YAML and is a string
            names = [n.strip() for n in names.split(",")]
        yield path.stem, names


def test_default_scenarios_only_ask_for_sensors_the_default_settings_provide():
    have, images = enabled_sensors(), captured_image_types()
    for name, names in scenarios():
        if name in NEEDS_NON_DEFAULT_SETTINGS:
            continue
        for sensor in names:
            if sensor in SENSOR_KEY:
                assert SENSOR_KEY[sensor] in have, f"{name} wants {sensor}, settings disable it"
            elif sensor in IMAGE_TYPE:
                assert IMAGE_TYPE[sensor] in images, f"{name} wants {sensor}, no such capture"


def test_the_exemption_list_is_not_stale():
    # If one of these stops asking for a non-default sensor, it should leave the list -- an
    # exemption nobody needs is how the check above gets quietly hollowed out.
    have = enabled_sensors()
    for name, names in scenarios():
        if name in NEEDS_NON_DEFAULT_SETTINGS:
            off = [s for s in names if s in SENSOR_KEY and SENSOR_KEY[s] not in have]
            assert off, f"{name} is exempt but asks for nothing the default settings lack"


def test_the_flight_sensors_are_never_disabled():
    # Without imu/gps/magnetometer PX4 arms and then auto-disarms on "ekf2 missing data",
    # which reads as a control bug and is not one. Whatever else gets turned off, not these.
    assert {"imu", "gps", "magnetometer", "barometer"} <= enabled_sensors()


def test_the_lidar_block_is_kept_even_though_it_is_off():
    # Deleting it would lose the tuned channel count, range and mounting offset, and the next
    # person to want a LiDAR would guess them again.
    assert "gpulidar" in (VEHICLE.get("Sensors") or {})
    assert VEHICLE["Sensors"]["gpulidar"].get("NumberOfChannels") == 16
