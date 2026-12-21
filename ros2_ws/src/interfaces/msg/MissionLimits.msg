# The hand-flying envelope, so the page can show it and see when it bites.      (SIM-50)
#
# PUBLISHED, NOT GUESSED. `SIM-47` put these bounds in the control node and nowhere else,
# which is right -- the node is the enforcer, because `ros2 topic pub` does not run the page.
# But it left the page unable to say what they were, so the fence was invisible until an
# operator pressed against it and slid silently along it. This is the readout.
#
# LATCHED (TRANSIENT_LOCAL): a browser opened at any time gets the current envelope, not the
# next change.

std_msgs/Header header

# --- what is in force right now, adjustable from the page --------------------------------
float32 step_max_m
float32 radius_max_m
float32 alt_min_m
float32 alt_max_m
float32 yaw_step_max_rad

# --- the ceilings the page CANNOT exceed -------------------------------------------------
#
# These come from the node's launch parameters. The page may tighten freely and loosen only up
# to these, so policy stays where it is recorded and the page adjusts inside it. A runtime
# value able to exceed its own launch parameter would make the parameter meaningless.
float32 step_max_ceiling_m
float32 radius_max_ceiling_m
float32 alt_max_ceiling_m

# --- where the fence is centred, ENU ------------------------------------------------------
#
# Re-read at every take-off, so the circle follows the aircraft between sorties. The page
# needs it to show distance-from-home BEFORE the fence bites rather than after.
float32 home_x
float32 home_y
bool home_valid

# The last bound that actually clamped a command, in the node's own words -- e.g.
# "radius 52.5 m -> fence 50.0 m". Empty when nothing has been clamped since the last
# take-off. This is what the page raises a banner on.
string last_clamp
