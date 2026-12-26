"""Any car openpilot supports, using only messages that look the same on all of them. Also the pattern a car file follows.

A car file says four things: which car it is (FINGERPRINTS), what to read (SERVICES, CAN_IDS, SENT_IDS), how to turn
that into the dashboard's own names (read), and what the pages should show and call things (PAGE).

read() fills three dicts. Leave out what the car does not have: the page then shows a dash, or hides the gauge when
PAGE does not list it.

  v    for the top bar and charts
         gear (1 up to GEARS, 0 park, 10 reverse), or gear_text ("D") when only the lever is known
         rpm, rpm_trans                   engine rpm; rpm going into the gearbox
         pedal_gas, car_gas               gas by foot; gas asked for by foot or cruise. Full scale is PAGE gas_full
         brake_user                       how hard the driver brakes. Full scale is PAGE brake_full
         op_pcm_speed, op_pcm_gas, op_brake           what openpilot sends the car (m/s, raw, raw)
         stock_pcm_speed, stock_pcm_gas, stock_brake  the same from the car's own cruise control
         acc_bars, econ_on, low_beams, high_beams
         wheels                           mph: front left, front right, rear left, rear right
         radar                            {id: (metres ahead, metres to the right, relative m/s, is it new)}
  x    for the Van (or Car) tab
         tires (psi, same order as wheels), tpms_warning, doors, belts, lights, headlights
         coolant_f, intake_f, outside_f, load, oil_life, fuel_pct, odo, dash_msg
         lat_g                            sideways push in g, left turn positive
         any name of your own             a gauge listed in PAGE["gauges"]
  sw   switches and warning lights, 1 or 0, by the names in PAGE["switches"]
"""
from collections import deque

GEAR_LETTER = {"park": "P", "reverse": "R", "neutral": "N", "drive": "D", "sport": "S", "low": "L", "brake": "B", "eco": "E", "manumatic": "M"}


class Generic:
  FINGERPRINTS = ()                              # openpilot's names for this car (carParams.carFingerprint)
  SERVICES = ("radarTracks", "deviceMotion")     # messages to subscribe to on top of the ones every car needs
  CAN_IDS = {}                                   # {bus: message ids} that read() uses, for tools/make_sample.py
  SENT_IDS = set()                               # the same for messages openpilot sends to the car
  GEARS = 0                                      # number of forward gears, 0 when the gear number is not known
  PAGE = {
    "name": "Any openpilot car", "title": "openpilot", "noun": "car", "acc_name": "Car's ACC",
    "gears": 0, "rpm_max": None, "gas_full": None, "brake_full": None, "brake_cmd_full": None, "cmd_gas_full": None,
    # parts of the pages to show: rpm, gears, pedals, commands, wheels, picture, fuel_used, econ, converter,
    # radar (read() always gives the radar's objects; without it the page draws the car ahead by itself).
    # set_whole_kmh: the car reports the set speed in whole km/h, fraction dropped, so the page adds it back
    "has": [],
    # [key, label, is it a warning]
    "switches": [["door", "Door open", 1], ["belt", "Driver's belt open", 1], ["vsa_off", "Stability control off", 1], ["park_brake", "Parking brake", 0],
                 ["brake_hold", "Brake hold", 0], ["main", "Cruise on", 0], ["blind_l", "Car in left blind spot", 0], ["blind_r", "Car in right blind spot", 0]],
    # heading, then [key, label, unit, low end, high end, usual from, usual to, decimals]
    "gauges": [["Battery and fuel", [["volts", "Battery", " V", 11, 16, 12.4, 14.8, 1], ["fuel_pct", "Fuel or charge", " %", 0, 100, 15, 100, 0]]]],
    "notes": {"van": "This is the plain page for a car that has no file of its own yet. It uses only what openpilot reports for every car. Not every car reports all of these, and an unlit switch can also mean the car doesn't say.",
              "trip": "A trip starts when the car is turned on.",
              "gforce": "Sideways is worked out from the comma's own motion sensor and the car's speed.",
              "following": ""},
  }

  def new_trip(self):
    """Called when the car has been off for a while and is on again."""

  def fuel_used(self):
    """Gallons this trip, or None."""
    return None

  def fuel_pct(self, x):
    return x.get("fuel_pct")

  def read(self, w, ev, t, v, x, sw):
    """w is the message's name and t the time in seconds. Called for carState and for everything in SERVICES."""
    if w == "carState":
      cs = ev.carState
      v["gear_text"] = GEAR_LETTER.get(str(cs.gearShifter))
      v["reverse"] = v["gear_text"] == "R"
      sw.update(door=int(cs.doorOpen), belt=int(cs.seatbeltUnlatched), vsa_off=int(cs.espDisabled), park_brake=int(cs.parkingBrake),
                brake_hold=int(cs.brakeHoldActive), main=int(cs.cruiseState.available), blind_l=int(cs.leftBlindspot), blind_r=int(cs.rightBlindspot))
      x["fuel_pct"] = round(cs.fuelGauge * 100) if cs.fuelGauge > 0 else None      # 0 = the car does not report it
    elif w == "radarTracks":
      # openpilot counts left as positive, the page right. An id is never used twice, so no object is ever "new" under an old id.
      v["radar"] = {p.trackId: (p.dRel, -p.yRel, p.vRel, 0) for p in ev.radarTracks.points}
    elif w == "deviceMotion":
      r = ev.deviceMotion.angularVelocityDevice    # z points down, so a right turn is positive
      x["lat_g"] = -r.z * v.get("v_ego", 0.0) / 9.81 if r.valid else None


class FuelLevel:
  """Steadies a fuel level reading. Turning and speeding up push the fuel around in the tank, so this gives the middle
  reading of the last few minutes. Five minutes is our own choice, not a standard. Counted in seconds, because replay
  reads every message and live does not."""
  WINDOW_S = 300
  FIRST_S = 5       # give something once there are this many seconds of readings
  GAP_S = 20        # no readings this long = the car was off, perhaps at a pump: start over
  FILL_S = 20       # standing still this long with clearly more fuel = filled up with the car on: start over

  def __init__(self, fill_step):
    self.fill_step = fill_step     # change in the raw reading that means a fill-up. Negative if a lower reading is fuller.
    self.q = deque()               # (time, reading), two a second at most
    self.still_t = None            # standing still since

  def add(self, t, raw, v_ego):
    q = self.q
    if v_ego > 0.1:
      self.still_t = None
    elif self.still_t is None or t < self.still_t:
      self.still_t = t
    if q and not 0 <= t - q[-1][0] <= self.GAP_S:
      q.clear()
    if not q or t - q[-1][0] >= 0.5:
      q.append((t, raw))
    while t - q[0][0] > self.WINDOW_S:
      q.popleft()
    if self.still_t is not None and t - self.still_t >= self.FILL_S:
      new = [r for s, r in q if s > t - self.FILL_S]
      old = [r for s, r in q if s <= t - self.FILL_S]
      if old and (middle(new) - middle(old)) / self.fill_step >= 1:
        while q[0][0] <= t - self.FILL_S:
          q.popleft()

  def value(self):
    return middle(r for _, r in self.q) if self.q and self.q[-1][0] - self.q[0][0] >= self.FIRST_S else None


def middle(xs):
  xs = sorted(xs)
  return xs[len(xs) // 2]
