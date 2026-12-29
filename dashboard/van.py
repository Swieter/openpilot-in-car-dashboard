"""Trip summary, GPS and the comma's own health for the Van, Trip and Comma tabs. Listens only, like the rest.

Kept apart from state.py so a mistake here cannot stop the main page (state.py catches anything raised). What the car
itself reports is read by its file in vehicles/, which fills x and sw here.
"""
import math
from collections import deque

from limits import G_MAX, check, sane
from vehicles.generic import Generic

EXTRA_SERVICES = ["deviceState", "peripheralState", "gpsLocationExternal", "gpsLocation"]
M_PER_MILE = 1609.344
SPIN_MPH = 6           # one wheel this much faster than another: more than the tightest turn makes
DAY_GAP_S = 4 * 3600   # van off this long ends the "all drives" totals; shorter stops (fuel, food) add up


def c_to_f(c):
  return c * 1.8 + 32


def rnd(x, d):
  return None if x is None else round(x, d)


def driving_mode(v):
  """Who sets the speed. On cars where openpilot only steers, the car's own cruise sets it but openpilot is still driving."""
  if v.get("long_active") or (v.get("op_enabled") and not v.get("op_long", True) and not v.get("gas_pressed")):
    return "openpilot"
  return "stock ACC" if v.get("cruise_on") and not v.get("op_enabled") else "manual"


class Van:
  def __init__(self, car=None):
    self.car = car or Generic()
    self.tires_last = None
    self.x = {}          # latest readings
    self.sw = {}         # switches and warning lights
    self.cpu_s = None    # smoothed processor load per core
    self.last_t = None   # carState clock
    self.new_day()
    self.new_trip()

  def new_day(self):
    # all drives since the last long stop added together, so a fuel or food stop does not zero the phone's Trip view
    self.day = {"sec": {"openpilot": 0.0, "stock ACC": 0.0, "manual": 0.0},
                "mi": {"openpilot": 0.0, "stock ACC": 0.0, "manual": 0.0}, "drives": 0}

  def new_trip(self):
    self.t0 = None
    self.miles = 0.0
    self.car.new_trip()
    self.sec = {"openpilot": 0.0, "stock ACC": 0.0, "manual": 0.0}
    self.mode_miles = {"openpilot": 0.0, "stock ACC": 0.0, "manual": 0.0}
    self.down = 0
    self.gear = None
    self.reset_gmax(by_hand=False)
    self.tires0 = None
    self.spin_t = None      # when a wheel last spun or locked
    self.trail = []         # (lat, lon) breadcrumbs for the Trip tab
    self.comma_max, self.comma_trace, self.comma_t = None, [], 0.0   # the comma's own temperature this trip
    self.recent = deque()   # (t, miles, gallons), about one a second, last minute

  def reset_gmax(self, by_hand=True):
    self.g_by_hand = by_hand   # True after the Reset most button, until the next trip
    self.gmax = {"left": 0.0, "right": 0.0, "brake": 0.0, "gas": 0.0}   # most g felt each way since a reset or a new trip, above 3 mph

  def ingest(self, w, ev, t, v):
    x = self.x
    if w == "carState":
      self._drive(t, v)
      x["door"] = bool(ev.carState.doorOpen)
      x["belt"] = bool(ev.carState.seatbeltUnlatched)
    elif w == "deviceState":
      ds = ev.deviceState
      self.x.update(comma_f=c_to_f(ds.maxTempC), comma_free=ds.freeSpacePercent, thermal=str(ds.thermalStatus))
      self._comma(ds, t)
    elif w in ("gpsLocationExternal", "gpsLocation"):
      self._gps(getattr(ev, w))
    elif w == "peripheralState":
      self.x["volts"] = ev.peripheralState.voltage / 1000
      try:
        self.x["fan_rpm"] = int(ev.peripheralState.fanSpeedRpm)
      except Exception:  # noqa: BLE001
        self.x["fan_rpm"] = None

  def car_read(self):
    """Called after the car's file has read a message: the first tire pressures of a trip are what "this trip" compares with."""
    tires = self.x.get("tires")
    if tires is not self.tires_last:
      self.tires_last = tires
      self.tires0 = [a if a is not None else b for a, b in zip(self.tires0 or [None] * len(tires), tires)] if tires else self.tires0

  def _comma(self, ds, t):
    """Workload and warmth of the comma itself. Each reading is optional: an openpilot update may drop one."""
    x = self.x
    for key, read in (("cpu", lambda: [int(c) for c in ds.cpuUsagePercent]), ("mem", lambda: int(ds.memoryUsagePercent)),
                      ("fan", lambda: int(ds.fanSpeedPercentDesired))):
      try:
        x[key] = read()
      except Exception:  # noqa: BLE001
        x[key] = None
    # the load spikes for a moment every minute: smooth each core over about 3 s (deviceState comes twice a second)
    if x["cpu"]:
      old = self.cpu_s if self.cpu_s and len(self.cpu_s) == len(x["cpu"]) else x["cpu"]
      self.cpu_s = [0.7 * o + 0.3 * c for o, c in zip(old, x["cpu"])]
      x["cpu"] = [round(c) for c in self.cpu_s]
    f = x["comma_f"]
    if f > 0 and sane("comma_f", f) is not None:
      self.comma_max = f if self.comma_max is None else max(self.comma_max, f)
      # warming up: one point every 10 s for the whole trip, thinned when it gets long
      if self.t0 is not None and (not self.comma_trace or t - self.comma_t >= 10):
        self.comma_t = t
        self.comma_trace.append([round((t - self.t0) / 60, 2), round(f)])
        if len(self.comma_trace) > 1500:
          self.comma_trace = self.comma_trace[::2]

  def _gps(self, g):
    """Position from the comma's own GPS. The trail keeps one point every 25 m or so, for this trip only."""
    if not getattr(g, "hasFix", True) or (g.latitude == 0 and g.longitude == 0) or not (abs(g.latitude) <= 90 and abs(g.longitude) <= 180):
      self.x["gps"] = None
      return
    lat, lon = g.latitude, g.longitude
    self.x["gps"] = {"lat": round(lat, 5), "lon": round(lon, 5), "alt_ft": round(g.altitude * 3.28084), "heading": round(g.bearingDeg) % 360,
                     "acc_ft": round(getattr(g, "horizontalAccuracy", 0) * 3.28084), "mph": round(g.speed * 2.23694, 1)}
    if self.trail:
      la, lo = self.trail[-1]
      if math.hypot((lat - la) * 111320, (lon - lo) * 111320 * math.cos(math.radians(lat))) < 25:
        return
    self.trail.append((round(lat, 5), round(lon, 5)))
    if len(self.trail) > 4000:           # very long trip: keep every other point
      self.trail = self.trail[::2]

  def _drive(self, t, v):
    if self.last_t is None or t - self.last_t > 120 or t < self.last_t:   # van was off: a new trip
      if self.last_t is None or t - self.last_t > DAY_GAP_S or t < self.last_t:   # off for hours (or the comma restarted): a new day
        self.new_day()
      self.new_trip()
      self.day["drives"] += 1
    dt = 0.0 if self.t0 is None else t - self.last_t
    if self.t0 is None:
      self.t0 = t
    self.last_t = t
    if 0 < dt < 2 and sane("mph", v.get("v_ego", 0.0) * 2.23694) is not None:
      mode = driving_mode(v)
      mi = v.get("v_ego", 0.0) * dt / M_PER_MILE
      self.miles += mi
      self.sec[mode] += dt
      self.mode_miles[mode] += mi
      self.day["sec"][mode] += dt
      self.day["mi"][mode] += mi
    # A spinning or locked wheel fools the speed, and so the acceleration worked out from it: no records then or just after.
    w = v.get("wheels")
    if w and max(w) - min(w) > SPIN_MPH:
      self.spin_t = t
    spun = self.spin_t is not None and 0 <= t - self.spin_t < 2
    la, a = self.x.get("lat_g"), v.get("a_ego")
    if la is not None and a is not None and abs(la) <= G_MAX and abs(a) <= G_MAX * 9.81 and not spun and v.get("v_ego", 0.0) > 1.34:
      m, lo = self.gmax, a / 9.81
      m["left"], m["right"] = max(m["left"], la), max(m["right"], -la)
      m["gas"], m["brake"] = max(m["gas"], lo), max(m["brake"], -lo)
    g = v.get("gear")
    if g and 1 <= g <= self.car.GEARS:
      if self.gear and g < self.gear and v.get("v_ego", 0) > 2:
        self.down += 1
      self.gear = g
    if not self.recent or t - self.recent[-1][0] >= 1:
      self.recent.append((t, self.miles, self.car.fuel_used() or 0.0))
      while t - self.recent[0][0] > 60:
        self.recent.popleft()

  def report(self, v):
    x, gal = self.x, self.car.fuel_used()
    mi60 = gal60 = 0.0
    if len(self.recent) > 1:
      mi60, gal60 = self.recent[-1][1] - self.recent[0][1], self.recent[-1][2] - self.recent[0][2]
    tires = x.get("tires")
    out = {
      "tires_psi": [rnd(p, 1) for p in tires] if tires else None,
      "tires_rise": [None if p is None or q is None else round(p - q, 1) for p, q in zip(tires, self.tires0)] if tires and self.tires0 else None,
      "tpms_warning": x.get("tpms_warning"), "coolant_f": rnd(x.get("coolant_f"), 0), "intake_f": rnd(x.get("intake_f"), 0),
      "volts": rnd(x.get("volts"), 1), "odo": rnd(x.get("odo"), 0),
      "door": x.get("door"), "belt": x.get("belt"), "headlights": x.get("headlights"),
      "doors": x.get("doors"), "belts": x.get("belts"), "lights": x.get("lights"),
      "sw": dict(self.sw), "fuel_pct": self.car.fuel_pct(x), "outside_f": rnd(x.get("outside_f"), 0), "oil_life": x.get("oil_life"),
      "load": rnd(x.get("load"), 0), "dash_msg": x.get("dash_msg"),
      "gps": x.get("gps"), "trail": self.trail[::max(1, len(self.trail) // 500)] + self.trail[-1:] if self.trail else [],
      "comma": {"cpu": x.get("cpu"), "mem": x.get("mem"), "fan": x.get("fan"), "fan_rpm": x.get("fan_rpm"),
                "max_f": rnd(self.comma_max, 0), "trace": self.comma_trace},
      "comma_f": rnd(x.get("comma_f"), 0), "comma_free": rnd(x.get("comma_free"), 0), "thermal": x.get("thermal"),
      "trip": {"miles": round(self.miles, 1), "min": round(sum(self.sec.values()) / 60, 1), "gal": rnd(gal, 2),
               "mpg": min(99, round(self.miles / gal, 1)) if gal and gal > 0.02 and self.miles > 0.3 else None,
               "mpg_1min": min(99, round(mi60 / gal60)) if gal60 > 0.0005 else None,
               "downshifts": self.down, "down_per_10mi": round(self.down / self.miles * 10, 1) if self.miles > 1 else None,
               "sec": {k: round(s) for k, s in self.sec.items()}, "mi": {k: round(s, 1) for k, s in self.mode_miles.items()}},
      "day": {"drives": self.day["drives"], "sec": {k: round(s) for k, s in self.day["sec"].items()},
              "mi": {k: round(s, 1) for k, s in self.day["mi"].items()}},
    }
    # any other gauge the car's file lists is passed on by its own name
    for _, rows in self.car.PAGE["gauges"]:
      for key, *_, digits in rows:
        out.setdefault(key, rnd(x.get(key), digits))
    return check(out)
