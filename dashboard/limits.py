"""What each value on the pages can believably be. Anything outside its range is replaced by None, which the pages show
as a dash: a missing number is better than a wrong one. The ranges are wide on purpose, so an unusual but real reading
still shows. `tools/check_values.py` prints the lowest and highest of each value in your own drives.
"""
import math

LIMITS = {
  # main feed: speeds in mph, acceleration in m/s2, distances in feet
  "mph": (-5, 160), "set_mph": (0, 130), "plan_mph": (-20, 160), "pcm_speed_mph": (0, 160), "a_ego": (-15, 15), "accel_cmd": (-6, 6), "a_target": (-15, 15),
  "rpm": (0, 9000), "rpm_in": (0, 9000), "gear": (0, 10), "pcm_gas": (0, 200), "lat_g": (-1.5, 1.5), "steer_deg": (-900, 900), "wheels": (0, 160),
  "lead_ft": (0, 1000), "lead_mph": (-160, 160), "closing_mph": (-200, 200), "gap_s": (0, 100), "heading": (0, 360),
  # Van, Trip and Comma tabs. Honda sends temperatures as deg C + 40, so exactly -40 is an empty message.
  "tires_psi": (0, 80), "coolant_f": (-39, 300), "intake_f": (-39, 250), "outside_f": (-39, 150), "volts": (6, 18), "fuel_pct": (0, 100),
  "load": (0, 100), "oil_life": (0, 100), "odo": (0, 1000000), "comma_f": (-39, 260), "comma_free": (0, 100),
}
RADAR_MPH = 150     # nothing on the road moves faster than this over the ground
G_MAX = 1.5         # more than a family car can do; for the "most g" record, which would otherwise keep one bad reading


def sane(key, x):
  """x, or None when it is not a believable number."""
  if isinstance(x, (list, tuple)):
    x = [sane(key, i) for i in x]
    return None if key == "wheels" and None in x else x     # the wheels are only shown compared with each other
  if isinstance(x, bool) or not isinstance(x, (int, float)):
    return x
  lo, hi = LIMITS.get(key, (-math.inf, math.inf))
  return x if math.isfinite(x) and lo <= x <= hi else None


def check(d):
  """The same dict with every value passed through sane(). Dicts inside it are checked too."""
  return {k: check(x) if isinstance(x, dict) else sane(k, x) for k, x in d.items()}
