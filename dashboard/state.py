"""Turns openpilot log events into one small dict the web page draws.

Works the same on recorded logs (replay) and on the comma (live), because both hand us
capnp log.Event objects. Read-only: only reads fields.
"""
from collections import deque

from limits import RADAR_MPH, check
from overlay import CAM_EVENTS, Overlay
from van import EXTRA_SERVICES, Van, driving_mode
from vehicles import SERVICES as CAR_SERVICES, pick

MS_TO_MPH = 2.23694
KPH_TO_MS = 1 / 3.6

# what every car needs. carParams (which car this is) comes first, so the right car file is in place for the rest.
BASE_SERVICES = ["carParams", "carState", "carControl", "longitudinalPlan", "radarState", "selfdriveState"] + EXTRA_SERVICES
SERVICES = BASE_SERVICES + CAR_SERVICES     # and what any car file reads


def rnd1(x):
  return None if x is None else round(x, 1)


class State:
  def __init__(self, history_s=60.0, hz=10.0, car=None):
    self.v = {}
    self.t = 0.0                      # seconds, event clock (logMonoTime)
    self.t0 = None
    self.last_gear = None
    self.shifts = deque()             # (t, +1 up / -1 down)
    self.history = deque(maxlen=int(history_s * hz) + 10)
    self.car = pick(None)()           # the car's own file, from vehicles/
    self.car_id = None                # (openpilot's name for the car, does openpilot do gas and brake), once known
    self.van = Van(self.car)          # trip, GPS, comma, and the Van tab's readings
    self.cam = Overlay()              # what openpilot sees, for the camera overlays
    self.errors = {}                  # service -> last error text, shown by /info
    if car:
      self.set_car(*car)

  def set_car(self, fingerprint, op_long=True):
    """Use the file for this car. Readings taken under another car's file are dropped, trip totals stay."""
    self.car_id = (fingerprint, bool(op_long))
    cls = pick(fingerprint)
    if type(self.car) is not cls:
      self.car = self.van.car = cls()
      self.v, self.van.x, self.van.sw = {}, {}, {}
      self.last_gear = None
      self.shifts.clear()
    self.v["op_long"] = bool(op_long)

  def ingest(self, ev):
    """Never raises: a field that a newer openpilot renamed or removed must not stop the dashboard."""
    try:
      w = ev.which()
      if w in CAM_EVENTS:
        self.cam.ingest(w, ev)
        return
      self._ingest(ev)
      self.van.ingest(w, ev, self.t, self.v)
    except Exception as e:  # noqa: BLE001
      w = "?"
      try:
        w = ev.which()
      except Exception:  # noqa: BLE001
        pass
      self.errors[w] = f"{type(e).__name__}: {str(e).splitlines()[0][:160]}"

  def _who(self, v):
    """openpilot, stock ACC or manual. The car's own ACC must last half a second to count: as openpilot lets go, the car
    reports cruise as still on for a frame or two, which is not ACC driving."""
    if v.get("op_enabled"):
      self._acc_since = None
      return "openpilot"
    if not v.get("cruise_on"):
      self._acc_since = None
      return "manual"
    if getattr(self, "_acc_since", None) is None:
      self._acc_since = self.t
    return "stock ACC" if self.t - self._acc_since >= 0.5 or self.t < self._acc_since else "manual"

  def _radar(self, tracks):
    """Objects that have lasted 0.3 s or more (half of all radar tracks flicker for less than that).
    A slot that has not been refreshed for 0.6 s is dropped, so nothing stays on screen if the radar goes quiet."""
    seen = self.__dict__.setdefault("_radar_seen", {})   # slot -> [first shown from, last tuple, time it last changed]
    out = []
    for k in list(tracks):
      tr = tracks[k]
      s = seen.get(k)
      if s is None or (tr[3] and tr is not s[1]):          # new slot, or the radar says a different object took it
        s = seen[k] = [self.t, tr, self.t]
      elif tr is not s[1]:
        s[1], s[2] = tr, self.t
      elif self.t - s[2] > 0.6 or self.t < s[2]:
        del tracks[k], seen[k]
        continue
      if self.t - s[0] >= 0.3 and abs(self.v.get("v_ego", 0.0) + tr[2]) * MS_TO_MPH <= RADAR_MPH:
        out.append([round(tr[1] * 3.28084, 1), round(tr[0] * 3.28084), round(tr[2] * MS_TO_MPH, 1)])
    for k in [k for k in seen if k not in tracks]:
      del seen[k]
    return out

  def _ingest(self, ev):
    w = ev.which()
    t = ev.logMonoTime * 1e-9
    if self.t0 is None:
      self.t0 = t
    # The dashboard's clock only moves forward. Live, the services are read one after another, so an event can be a
    # little older than one already seen; letting the clock step back made the page think the van had gone quiet.
    # A step back of more than 5 s is a real restart of the clock and is taken as it is.
    if t > self.t or t < self.t - 5.0:
      self.t = t
    v = self.v
    if w == "carState":
      cs = ev.carState
      self.car_t = t                  # the van only sends this while it is on
      v.update(v_ego=cs.vEgo, a_ego=cs.aEgo, v_cruise=cs.vCruise * KPH_TO_MS if cs.vCruise < 250 else 0.0,
               gas_pressed=cs.gasPressed, brake_pressed=cs.brakePressed,
               cruise_on=cs.cruiseState.enabled,
               steer_deg=float(getattr(cs, "steeringAngleDeg", 0.0)), steer_hands=bool(getattr(cs, "steeringPressed", False)),
               blink_l=bool(getattr(cs, "leftBlinker", False)), blink_r=bool(getattr(cs, "rightBlinker", False)))
    elif w == "carControl":
      cc = ev.carControl
      v.update(op_enabled=cc.enabled, long_active=cc.longActive, lat_active=bool(getattr(cc, "latActive", False)), accel_cmd=cc.actuators.accel)
    elif w == "longitudinalPlan":
      lp = ev.longitudinalPlan
      # what is limiting the plan right now: cruise (set speed), lead0/lead1 (a lead car) or e2e (the driving model)
      v.update(a_target=lp.aTarget, plan_source=str(getattr(lp, "longitudinalPlanSource", "")))
    elif w == "radarState":
      l1 = ev.radarState.leadOne
      v.update(lead=bool(l1.present), lead_d=l1.dRel, lead_vrel=l1.vRel, lead_v=l1.vLead, lead_y=float(getattr(l1, "yRel", 0.0)))
    elif w == "selfdriveState":
      ss = ev.selfdriveState
      # openpilot 1.0 removed experimentalMode and stopped setting longitudinalPlan.allowThrottle; neither is shown
      v.update(alert1=ss.alertText1, alert2=ss.alertText2, alert_status=str(getattr(ss, "alertStatus", "normal")), personality=str(getattr(ss, "personality", "")))
    elif w == "carParams":
      self.set_car(ev.carParams.carFingerprint, ev.carParams.openpilotLongitudinalControl)   # "MOCK" when openpilot does not know the car
    if w == "carState" or w in self.car.SERVICES:
      self.car.read(w, ev, self.t, v, self.van.x, self.van.sw)
      self.van.car_read()
      top, g = self.car.GEARS, v.get("gear")
      if g is not None and self.last_gear is not None and g != self.last_gear and 1 <= g <= top and 1 <= self.last_gear <= top:
        self.shifts.append((t, 1 if g > self.last_gear else -1))
      if g is not None:
        self.last_gear = g

  def _heading(self, v_ego):
    """Which way the van points, in degrees from north, from the comma's GPS (its direction of travel; there is no
    magnetic compass in the feed). GPS direction is noise when stopped, so the last moving value is kept."""
    g = self.van.x.get("gps")
    if g and g.get("heading") is not None and v_ego > 2.0:
      self._hdg = g["heading"]
    return getattr(self, "_hdg", None)

  def frame(self):
    v = self.v
    t = self.t
    while self.shifts and self.shifts[0][0] < t - 60:
      self.shifts.popleft()
    mode, op_long = driving_mode(v), v.get("op_long", True)
    stock = mode == "stock ACC"
    v_ego = v.get("v_ego", 0.0)
    lead = v.get("lead", False)
    f = {
      "t": round(t - (self.t0 or t), 2),
      # False: van off, the numbers are old. Live, the services are read one after another, so the newest event seen (t) can be
      # a little OLDER than the last carState; only a gap of seconds either way means the van stopped talking.
      "car_live": getattr(self, "car_t", None) is not None and abs(t - self.car_t) < 3.0,
      "mode": mode,
      "mph": v_ego * MS_TO_MPH,
      "set_mph": v.get("v_cruise", 0.0) * MS_TO_MPH if mode != "manual" else None,
      "a_ego": v.get("a_ego"),
      "accel_cmd": v.get("accel_cmd") if mode == "openpilot" and op_long else None,
      "a_target": v.get("a_target") if mode == "openpilot" and op_long else None,
      "limited_by": {"cruise": "set speed", "e2e": "model"}.get(v.get("plan_source"), "lead car" if str(v.get("plan_source", "")).startswith("lead") else None) if mode == "openpilot" and op_long else None,
      # Where openpilot's planned acceleration would put the van 2.5 s from now. Not longitudinalPlan.speeds: that is
      # only the lead-car solver's answer, and reads about 10 mph high whenever the set speed or the model is in charge.
      "plan_mph": (v_ego + v["a_target"] * 2.5) * MS_TO_MPH if mode == "openpilot" and op_long and v.get("a_target") is not None else None,
      "gear": v.get("gear"), "gear_text": v.get("gear_text"), "reverse": v.get("reverse", False),
      "op_long": op_long,             # False: openpilot only steers, and the car's own cruise control does gas and brake
      "rpm": v.get("rpm"),
      "rpm_in": v.get("rpm_trans"),   # transmission input speed, after the torque converter; rpm minus this is converter slip
      "car_gas": v.get("car_gas"),
      "pedal_gas": v.get("pedal_gas"),
      "torque": v.get("torque_est"),
      "pcm_speed_mph": (v.get("stock_pcm_speed") if stock else v.get("op_pcm_speed") if mode == "openpilot" else None),
      "pcm_gas": (v.get("stock_pcm_gas") if stock else v.get("op_pcm_gas") if mode == "openpilot" else None),
      "acc_bars": v.get("acc_bars") if stock else None,   # following distance picked for the car's own cruise, 1 (close) to 4
      "brake_cmd": (v.get("stock_brake") if stock else v.get("op_brake") if mode == "openpilot" else None),
      "lead": lead,
      "lead_ft": v.get("lead_d", 0) * 3.28084 if lead else None,
      "lead_mph": v.get("lead_v", 0) * MS_TO_MPH if lead else None,
      "closing_mph": -v.get("lead_vrel", 0) * MS_TO_MPH if lead else None,
      "gap_s": (v.get("lead_d", 0) / v_ego) if lead and v_ego > 2 else None,
      "downshifts_60s": sum(1 for _, s in self.shifts if s < 0),
      "upshifts_60s": sum(1 for _, s in self.shifts if s > 0),
      "gas_pressed": v.get("gas_pressed", False),
      "brake_pressed": v.get("brake_pressed", False),
      # radar objects: [feet to the right, feet ahead, relative speed mph]; the lead openpilot picked is sent separately
      "radar": self._radar(v.get("radar", {})),
      "lead_x_ft": round(-v.get("lead_y", 0.0) * 3.28084, 1) if lead else None,
      "brake_user": v.get("brake_user"),
      "wheels": [round(w, 2) for w in v["wheels"]] if v.get("wheels") else None,
      "steer_deg": rnd1(v.get("steer_deg")), "steer_hands": v.get("steer_hands", False), "lat_active": v.get("lat_active", False),
      # automatic braking is shown whichever system asked for it, also while the driver has a foot on a pedal
      "brake_auto": v.get("stock_brake") if stock else v.get("op_brake") if v.get("op_enabled") else None,
      # who has the van: stays "openpilot" while the driver overrides with the gas pedal (mode above drops to manual then)
      "who": self._who(v),
      "override": bool(v.get("op_enabled") and mode != "openpilot"),
      "blink_l": v.get("blink_l", False), "blink_r": v.get("blink_r", False),
      "low_beams": v.get("low_beams"), "high_beams": v.get("high_beams"),
      "personality": v.get("personality", ""),
      "alert": " ".join(x for x in (v.get("alert1"), v.get("alert2")) if x),
      "alert1": v.get("alert1") or "", "alert2": v.get("alert2") or "", "alert_status": v.get("alert_status", "normal"),
      "econ": v.get("econ_on"),
      "lat_g": self.van.x.get("lat_g"),
      "heading": self._heading(v_ego),
      "odo": round(self.van.x["odo"]) if self.van.x.get("odo") else None,
      "g_max": {k: round(x, 3) for k, x in self.van.gmax.items()}, "g_since": "reset" if self.van.g_by_hand else "trip",   # this trip, kept here so every screen agrees
    }
    if f["pcm_speed_mph"] is not None:
      # the command reads 0 for an instant at engage; not a real target, so leave a gap
      f["pcm_speed_mph"] = f["pcm_speed_mph"] * MS_TO_MPH if f["pcm_speed_mph"] > 0.5 else None
    for k, x in f.items():
      if isinstance(x, float):
        f[k] = round(x, 3)
    return check(f)
