"""Extra van readings and a trip summary for the Van, Trip and Comma tabs. Listens only, like the rest.

Kept apart from state.py so a mistake here cannot stop the main page (state.py catches anything raised).
Tire pressures (0x335, 2 kPa per count, sent as FR, FL, RR, RL), coolant and intake air (0x324, deg C + 40) were
checked against the van's display and a scan tool. Fuel used (0x324 bytes 2-3, about 0.1 mL per count) and fuel level
are approximate.
"""
import math
from collections import deque

EXTRA_SERVICES = ["deviceState", "peripheralState", "gpsLocationExternal", "gpsLocation"]
PSI_PER_COUNT = 2 * 0.1450377
# 0.1 mL per count, times 1.045: over one tank-to-tank leg the counter gave 44.3 L against 46.3 L at the pump.
GAL_PER_COUNT = 0.0001 / 3.785412 * 1.045
TANK_GAL = 19.5
# Fuel level: turning and speeding up push the fuel around, so the page shows the middle reading of the last few minutes.
# Five minutes is our own choice, not a standard. Counted in seconds, because replay reads every message and live does not.
FUEL_WINDOW_S = 300
FUEL_FIRST_S = 5       # show something once there are this many seconds of readings
FUEL_GAP_S = 20        # no readings this long = the van was off, perhaps at a pump: start over
FUEL_FILL_S = 20       # standing still this long with at least FUEL_FILL_RAW more fuel = filled up with the van on: start over
FUEL_FILL_RAW = 16     # about 2 gallons
M_PER_MILE = 1609.344
DAY_GAP_S = 4 * 3600   # van off this long ends the "all drives" totals; shorter stops (fuel, food) add up
ADDRS = {0x335, 0x333, 0x324, 0x516, 0x374, 0x94, 0x305, 0x405, 0x37B,
         0x326, 0x1A4, 0x309, 0x372, 0x221, 0x1A3, 0x371, 0x454, 0x389}   # second row: switches and gauges
CAM_ADDRS = {0x33D}   # read on the camera's side (bus 2), where Honda's own lane keeping state is
# Codes for the message on the van's own dash (0x374 byte 4). MESSAGES were matched to something seen on this van. The
# rest are opendbc's names, not seen here, so the page marks them with a question mark.
MESSAGES = {81: "front passenger belt", 113: "low tire pressure", 185: "forward collision warning", 187: "steering required",
            189: "lane departure", 222: "hood open"}
MESSAGES_UNSEEN = {7: "low fuel", 51: "ACC problem", 55: "collision braking problem", 75: "key not detected", 79: "fasten seat belt",
                   111: "LKAS problem", 131: "brake system problem", 132: "brake hold problem", 139: "press brake to release parking brake",
                   161: "door open"}


def dash_message(code):
  """Text for the dash message, None when there is none."""
  if not code:
    return None
  return MESSAGES.get(code) or (MESSAGES_UNSEEN[code] + "?" if code in MESSAGES_UNSEEN else f"code {code}")


def c_to_f(c):
  return c * 1.8 + 32


def middle(xs):
  xs = sorted(xs)
  return xs[len(xs) // 2]


def rnd(x, d):
  return None if x is None else round(x, d)


class Van:
  def __init__(self):
    self.x = {}          # latest readings
    self.sw = {}         # switches and warning lights, see _switches
    self.fuel_lvl = deque()   # (time, raw fuel level), two a second at most, see _fuel
    self.still_t = None       # standing still since
    self.now = 0.0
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
    self.gal = 0.0
    self.fuel_raw = None
    self.sec = {"openpilot": 0.0, "stock ACC": 0.0, "manual": 0.0}
    self.mode_miles = {"openpilot": 0.0, "stock ACC": 0.0, "manual": 0.0}
    self.down = 0
    self.gear = None
    self.reset_gmax(by_hand=False)
    self.tires0 = None
    self.trail = []         # (lat, lon) breadcrumbs for the Trip tab
    self.comma_max, self.comma_trace, self.comma_t = None, [], 0.0   # the comma's own temperature this trip
    self.recent = deque()   # (t, miles, gallons), about one a second, last minute

  def reset_gmax(self, by_hand=True):
    self.g_by_hand = by_hand   # True after the Reset most button, until the next trip
    self.gmax = {"left": 0.0, "right": 0.0, "brake": 0.0, "gas": 0.0}   # most g felt each way since a reset or a new trip, above 3 mph

  def ingest(self, w, ev, t, v):
    self.now = t
    if w == "carState":
      self._drive(t, v)
      self.x["door"] = bool(ev.carState.doorOpen)
      self.x["belt"] = bool(ev.carState.seatbeltUnlatched)
    elif w == "can":
      for m in ev.can:
        if m.src == 0 and m.address in ADDRS:
          self._can(m.address, bytes(m.dat))
        elif m.src == 2 and m.address in CAM_ADDRS:
          self.sw["lkas"] = bytes(m.dat)[0] & 1   # LKAS_HUD: LKAS_READY, follows the LKAS button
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
    if f > 0:
      self.comma_max = f if self.comma_max is None else max(self.comma_max, f)
      # warming up: one point every 10 s for the whole trip, thinned when it gets long
      if self.t0 is not None and (not self.comma_trace or t - self.comma_t >= 10):
        self.comma_t = t
        self.comma_trace.append([round((t - self.t0) / 60, 2), round(f)])
        if len(self.comma_trace) > 1500:
          self.comma_trace = self.comma_trace[::2]

  def _gps(self, g):
    """Position from the comma's own GPS. The trail keeps one point every 25 m or so, for this trip only."""
    if not getattr(g, "hasFix", True) or (g.latitude == 0 and g.longitude == 0):
      self.x["gps"] = None
      return
    lat, lon = g.latitude, g.longitude
    self.x["gps"] = {"lat": round(lat, 5), "lon": round(lon, 5), "alt_ft": round(g.altitude * 3.28084), "heading": round(g.bearingDeg % 360),
                     "acc_ft": round(getattr(g, "horizontalAccuracy", 0) * 3.28084), "mph": round(g.speed * 2.23694, 1)}
    if self.trail:
      la, lo = self.trail[-1]
      if math.hypot((lat - la) * 111320, (lon - lo) * 111320 * math.cos(math.radians(lat))) < 25:
        return
    self.trail.append((round(lat, 5), round(lon, 5)))
    if len(self.trail) > 4000:           # very long trip: keep every other point
      self.trail = self.trail[::2]

  def _can(self, a, d):
    x = self.x
    if a == 0x335 and all(50 < b < 250 for b in d[:4]):
      # Sent as front right, front left, rear right, rear left. Each corner was proven by letting air out and
      # pumping it back, one tire at a time.
      # Kept here as front left, front right, rear left, rear right, the order the page draws them.
      x["tires"] = [d[i] * PSI_PER_COUNT for i in (1, 0, 3, 2)]
      if self.tires0 is None:
        self.tires0 = x["tires"]
    elif a == 0x333:
      x["tpms_warning"] = bool((d[0] >> 1) & 1)
    elif a == 0x324 and d[0]:
      x["coolant_f"], x["intake_f"] = c_to_f(d[0] - 40), c_to_f(d[1] - 40)
      raw = (d[2] << 8) | d[3]
      if self.fuel_raw is not None:
        step = (raw - self.fuel_raw) & 0xFFFF
        if step < 5000:      # a bigger jump is the van resetting its counter, not fuel
          self.gal += step * GAL_PER_COUNT
      self.fuel_raw = raw
    elif a == 0x516:
      x["odo"] = ((d[0] << 16) | (d[1] << 8) | d[2]) * 1000 / M_PER_MILE
      if len(d) >= 4:
        self.sw["cmbs_off"] = (d[3] >> 7) & 1
    elif a == 0x94 and len(d) >= 4:
      # KINEMATICS. Sideways acceleration is the 10 bits at 19|10 (0.0488 m/s2 per count, offset -25.0, right
      # positive), checked against the comma's own accelerometer. The first 10 bits, which opendbc names
      # LAT_ACCEL, are really yaw rate. The page wants left turn positive, so the sign is flipped here.
      g = -((((d[2] & 0x0F) << 6) | (d[3] >> 2)) * 0.0488 - 25.0) / 9.81
      x["lat_g"] = 0.9 * x.get("lat_g", g) + 0.1 * g     # 100 Hz signal: about 0.1 s of smoothing for the g-force ball
    elif a == 0x374:
      x["headlights"] = bool((d[6] >> 6) & 1)
      self.sw["wiper_sw"] = (d[6] >> 4) & 3        # 0 off, 1 intermittent, 2 low, 3 high or mist
      x["dash_msg"] = dash_message(d[4])
      if d[0]:                                     # reads 0 (-40) for a moment at start-up
        x["outside_f"] = c_to_f(d[0] - 40)
    elif a == 0x405 and len(d) >= 6:   # DOORS_STATUS: every door proven by opening them one at a time in a known order
      self.sw["low_fuel"] = (d[0] >> 2) & 1   # low fuel light (seen once, so still a guess in the map)
      x["doors"] = {"fl": (d[4] >> 5) & 1, "fr": (d[4] >> 6) & 1, "rl": (d[4] >> 7) & 1, "rr": d[5] & 1, "tail": (d[5] >> 1) & 1}
    elif a == 0x305 and len(d) >= 2:   # SEATBELT_STATUS: front seats only, the van reports nothing for the rear rows
      belt = lambda latched, unlatched: "buckled" if latched else "unbuckled" if unlatched else None
      x["belts"] = {"driver": belt((d[1] >> 5) & 1, (d[1] >> 4) & 1), "pass": belt((d[1] >> 3) & 1, (d[1] >> 2) & 1),
                    "pass_seated": bool((d[1] >> 7) & 1)}    # passenger airbag on = someone is in the seat
    elif a == 0x37B and len(d) >= 5:   # STALK_STATUS_2
      x["lights"] = {"low": (d[4] >> 3) & 1, "high": (d[4] >> 2) & 1, "park": (d[4] >> 4) & 1}
      self.sw.update(defrost=(d[2] >> 5) & 1, wiping=d[2] & 1, park_lights=(d[4] >> 4) & 1)
    else:
      self._switches(a, d)

  def _switches(self, a, d):
    """Switches, modes and warning lights. Bit positions were proven with the van parked, one switch at a time."""
    sw = self.sw
    if a == 0x326 and len(d) >= 4:      # SCM_FEEDBACK
      sw.update(park_brake=(d[3] >> 5) & 1, main=(d[3] >> 4) & 1)
      self._fuel(self.now, d[1])
    elif a == 0x1A4 and len(d) >= 6:    # VSA_STATUS
      sw.update(vsa_off=(d[3] >> 4) & 1, brake_hold=(d[5] >> 5) & 1)
    elif a == 0x309 and len(d) >= 7:    # CAR_SPEED: LOCK_STATUS 1 unlocked, 2 locked
      sw["locked"] = {1: 0, 2: 1}.get(d[6] >> 6)
    elif a == 0x372 and len(d) >= 2:    # GAUGE_FLAGS
      sw.update(hood=(d[0] >> 3) & 1, ac=(d[1] >> 4) & 1)
    elif a == 0x221 and len(d) >= 5:    # ECON_STATUS
      sw["snow"] = (d[4] >> 6) & 1
    elif a == 0x1A3 and len(d) >= 5:    # GEARBOX_AUTO: GEAR_SHIFTER 10 = S
      sw["sport"] = int((d[4] & 0x0F) == 10)
      gear = d[1] >> 4                 # MANUAL_GEAR: the gear picked with the paddles, 0 when the gearbox chooses
      if gear <= 9:                    # 14 shows for a moment now and then, probably a press it refused
        sw["paddle"] = gear
    elif a == 0x389 and len(d) >= 1:    # POWERTRAIN_SLOW: ENGINE_LOAD, within 1% of a scan tool's value 04
      self.x["load"] = d[0] / 2.55
    elif a == 0x371 and len(d) >= 7:    # AC_LOAD: 0 when the compressor is off
      sw["compressor"] = int(d[6] > 0)
    elif a == 0x454 and len(d) >= 1:    # MAINTENANCE_MINDER
      if d[0] <= 100:
        self.x["oil_life"] = d[0]

  def _fuel_pct(self):
    """Rough fuel level. Raw runs backwards (higher = emptier); gallons used is about 0.122 x (raw - 53)."""
    if not self.fuel_lvl or self.fuel_lvl[-1][0] - self.fuel_lvl[0][0] < FUEL_FIRST_S:
      return None
    raw = middle(r for _, r in self.fuel_lvl)
    return round(max(0.0, min(100.0, (1 - 0.122 * (raw - 53) / TANK_GAL) * 100)))

  def _fuel(self, t, raw):
    q = self.fuel_lvl
    if q and not 0 <= t - q[-1][0] <= FUEL_GAP_S:
      q.clear()
    if not q or t - q[-1][0] >= 0.5:
      q.append((t, raw))
    while t - q[0][0] > FUEL_WINDOW_S:
      q.popleft()
    if self.still_t is not None and t - self.still_t >= FUEL_FILL_S:
      new = [r for s, r in q if s > t - FUEL_FILL_S]
      old = [r for s, r in q if s <= t - FUEL_FILL_S]
      if old and middle(old) - middle(new) >= FUEL_FILL_RAW:   # raw runs backwards: lower is fuller
        while q[0][0] <= t - FUEL_FILL_S:
          q.popleft()

  def _drive(self, t, v):
    if v.get("v_ego", 0.0) > 0.1:
      self.still_t = None
    elif self.still_t is None or t < self.still_t:
      self.still_t = t
    if self.last_t is None or t - self.last_t > 120 or t < self.last_t:   # van was off: a new trip
      if self.last_t is None or t - self.last_t > DAY_GAP_S or t < self.last_t:   # off for hours (or the comma restarted): a new day
        self.new_day()
      self.new_trip()
      self.day["drives"] += 1
    dt = 0.0 if self.t0 is None else t - self.last_t
    if self.t0 is None:
      self.t0 = t
    self.last_t = t
    if 0 < dt < 2:
      mode = "openpilot" if v.get("long_active") else "stock ACC" if v.get("cruise_on") and not v.get("op_enabled") else "manual"
      mi = v.get("v_ego", 0.0) * dt / M_PER_MILE
      self.miles += mi
      self.sec[mode] += dt
      self.mode_miles[mode] += mi
      self.day["sec"][mode] += dt
      self.day["mi"][mode] += mi
    la, a = self.x.get("lat_g"), v.get("a_ego")
    if la is not None and a is not None and v.get("v_ego", 0.0) > 1.34:
      m, lo = self.gmax, a / 9.81
      m["left"], m["right"] = max(m["left"], la), max(m["right"], -la)
      m["gas"], m["brake"] = max(m["gas"], lo), max(m["brake"], -lo)
    g = v.get("gear")
    if g and 1 <= g <= 9:
      if self.gear and g < self.gear and v.get("v_ego", 0) > 2:
        self.down += 1
      self.gear = g
    if not self.recent or t - self.recent[-1][0] >= 1:
      self.recent.append((t, self.miles, self.gal))
      while t - self.recent[0][0] > 60:
        self.recent.popleft()

  def report(self, v):
    x = self.x
    mi60 = gal60 = 0.0
    if len(self.recent) > 1:
      mi60, gal60 = self.recent[-1][1] - self.recent[0][1], self.recent[-1][2] - self.recent[0][2]
    tires = x.get("tires")
    return {
      "tires_psi": [round(p, 1) for p in tires] if tires else None,
      "tires_rise": [round(p - q, 1) for p, q in zip(tires, self.tires0)] if tires and self.tires0 else None,
      "tpms_warning": x.get("tpms_warning"), "coolant_f": rnd(x.get("coolant_f"), 0), "intake_f": rnd(x.get("intake_f"), 0),
      "volts": rnd(x.get("volts"), 1), "odo": rnd(x.get("odo"), 0),
      "door": x.get("door"), "belt": x.get("belt"), "headlights": x.get("headlights"),
      "doors": x.get("doors"), "belts": x.get("belts"), "lights": x.get("lights"),
      "sw": dict(self.sw), "fuel_pct": self._fuel_pct(), "outside_f": rnd(x.get("outside_f"), 0), "oil_life": x.get("oil_life"),
      "load": rnd(x.get("load"), 0), "dash_msg": x.get("dash_msg"),
      "gps": x.get("gps"), "trail": self.trail[::max(1, len(self.trail) // 500)] + self.trail[-1:] if self.trail else [],
      "comma": {"cpu": x.get("cpu"), "mem": x.get("mem"), "fan": x.get("fan"), "fan_rpm": x.get("fan_rpm"),
                "max_f": rnd(self.comma_max, 0), "trace": self.comma_trace},
      "comma_f": rnd(x.get("comma_f"), 0), "comma_free": rnd(x.get("comma_free"), 0), "thermal": x.get("thermal"),
      "trip": {"miles": round(self.miles, 1), "min": round(sum(self.sec.values()) / 60, 1), "gal": round(self.gal, 2),
               "mpg": round(self.miles / self.gal, 1) if self.gal > 0.02 and self.miles > 0.3 else None,
               "mpg_1min": min(99, round(mi60 / gal60)) if gal60 > 0.0005 else None,
               "downshifts": self.down, "down_per_10mi": round(self.down / self.miles * 10, 1) if self.miles > 1 else None,
               "sec": {k: round(s) for k, s in self.sec.items()}, "mi": {k: round(s, 1) for k, s in self.mode_miles.items()}},
      "day": {"drives": self.day["drives"], "sec": {k: round(s) for k, s in self.day["sec"].items()},
              "mi": {k: round(s, 1) for k, s in self.day["mi"].items()}},
    }
