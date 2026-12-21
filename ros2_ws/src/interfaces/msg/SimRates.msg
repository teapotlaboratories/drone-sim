# How fast the simulation and its cameras are actually going.                   (SIM-55)
#
# Exists because "is the video laggy, or is the sim slow?" took four separate measurements to
# answer by hand -- and one of them was misleading. The page should be able to answer it.

std_msgs/Header header

# --- is the simulation keeping up? --------------------------------------------------------
#
# Sim seconds per wall second, measured over a window. 1.0 means real time. THIS is the
# "simulation framerate" question: a renderer drawing slowly still advances /clock in step
# with wall time, while a simulator that cannot keep up does not.
float32 realtime_factor

# Wall time minus /clock, in seconds. A FIXED offset is an epoch difference and harmless --
# AirSim's clock sits ~1.5 s behind wall time here. A GROWING one is the simulator falling
# behind, and is what realtime_factor above reports. Published because comparing an AirSim
# image stamp against wall time reads as 1.4 s of latency that does not exist, and anyone
# looking at frame ages needs this number beside them.
float32 clock_offset_s

# --- measured camera rates, Hz ------------------------------------------------------------
#
# From the COMPRESSED topics -- the same payloads web_video_server already subscribes to, so
# this is one more local subscriber rather than a new stream. -1 means the topic has produced
# nothing in the measurement window, which is not the same as 0 Hz and must not look like it.
float32 chase_hz
float32 onboard_hz
float32 depth_hz

# What each rate is capped at by configuration, so a number that looks low can be told apart
# from a number that IS low. chase_fps and depth_view's max_hz are this project's own choices;
# the onboard camera is limited by the AirSim RPC image ceiling and has no configured cap here.
float32 chase_cap_hz
float32 depth_cap_hz
