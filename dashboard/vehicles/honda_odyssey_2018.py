"""2018 Honda Odyssey (US, Honda Nidec): what its messages mean and how the pages should show them.

Signal positions start from comma's opendbc (big-endian) and are corrected where this van differs. The full map, with
how each signal was checked: https://github.com/Swieter/honda-odyssey-2018-can
openpilot gives the 2018 to 2020 US Odyssey one name, so this file is used for all three. Only a 2018 was checked.

Tire pressures (0x335, 2 kPa per count, sent as FR, FL, RR, RL), coolant and intake air (0x324, deg C + 40) were
checked against the van's display and a scan tool. Fuel used (0x324 bytes 2-3, about 0.1 mL per count) is
approximate. Fuel level (0x326 byte 1) follows a scan tool's percent. Nothing here sends anything.
"""
from vehicles.generic import FuelLevel, Generic

KPH_TO_MS = 1 / 3.6
M_PER_MILE = 1609.344
PSI_PER_COUNT = 2 * 0.1450377
# 0.1 mL per count, times 1.045: over one tank-to-tank leg the counter gave 44.3 L against 46.3 L at the pump.
GAL_PER_COUNT = 0.0001 / 3.785412 * 1.045
FUEL_FILL_RAW = -16     # about 2 gallons more. The raw level runs backwards: lower is fuller.


def _u16(d, i):
  return (d[i] << 8) | d[i + 1]


def _s16(d, i):
  v = _u16(d, i)
  return v - 0x10000 if v & 0x8000 else v


# Powertrain bus (src 0): what the van is doing
CAN = {
  # Engine RPM comes from POWERTRAIN_DATA (0x17C). The field the Honda DBC also calls ENGINE_RPM in ENGINE_DATA (0x158)
  # reads exactly 0 on this van while stopped in Drive with the engine idling at about 700, and runs a little under
  # 0x17C at low speed, so it behaves like a shaft speed past the torque converter. Kept as rpm_trans, not shown.
  0x158: lambda d: {"rpm_trans": _u16(d, 2)},
  0x17C: lambda d: {"pedal_gas": d[0], "rpm": _u16(d, 2)} if len(d) >= 4 else {"pedal_gas": d[0]},
  0x130: lambda d: {"torque_est": _s16(d, 0), "torque_req": _s16(d, 2)},  # GAS_PEDAL_2 (Nm)
  0x1A3: lambda d: {"gear": d[1] & 0x0F},                                 # GEARBOX_AUTO: TRANS_TARGET_GEAR
  0x13C: lambda d: {"car_gas": d[4]},                                     # CAR_GAS: gas asked for, by foot or by cruise. Not the throttle plate.
  0x221: lambda d: {"econ_on": (d[2] >> 7) & 1},                          # ECON_STATUS
  0x1A4: lambda d: {"brake_user": max(0.0, _u16(d, 0) * 0.015625 - 1.609375)},   # VSA_STATUS: USER_BRAKE (gradual; about 0 to 4)
  0x1D0: lambda d: {"wheels": [w * 0.01 * 0.621371 for w in (                 # WHEEL_SPEEDS, mph: FL, FR, RL, RR
    _u16(d, 0) >> 1, ((d[1] & 1) << 14) | (d[2] << 6) | (d[3] >> 2),
    ((d[3] & 3) << 13) | (d[4] << 5) | (d[5] >> 3), ((d[5] & 7) << 12) | (d[6] << 4) | (d[7] >> 4))]} if len(d) >= 8 else {},
  0x37B: lambda d: {"low_beams": (d[4] >> 3) & 1, "high_beams": (d[4] >> 2) & 1},  # STALK_STATUS_2
}

# Camera bus (src 2): what Honda's own ACC is commanding (drives the van when openpilot is off)
STOCK = {
  0x30C: lambda d: {"stock_pcm_speed": _u16(d, 0) * 0.01 * KPH_TO_MS, "stock_pcm_gas": d[2],
                    **({"acc_bars": d[5] >> 6 or 4} if len(d) >= 6 else {})},   # HUD_DISTANCE: 1, 2, 3 bars, and 0 for 4
  0x1FA: lambda d: {"stock_brake": _u16(d, 0) >> 6},
}

# sendcan (src 0/128): what openpilot transmitted
SENT = {
  0x30C: lambda d: {"op_pcm_speed": _u16(d, 0) * 0.01 * KPH_TO_MS, "op_pcm_gas": d[2]},
  0x1FA: lambda d: {"op_brake": _u16(d, 0) >> 6},
}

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


def radar_track(addr, d, tracks):
  """Nidec radar (bus 1, 0x430-0x445), one object per message, same layout openpilot's radar_interface reads.
  Stores (metres ahead, metres to the right, relative speed m/s, new-object flag); an empty slot reports 255 m and is dropped."""
  if len(d) < 5:
    return
  dist = ((d[0] << 4) | (d[1] >> 4)) * 0.0625
  if dist >= 255:
    tracks.pop(addr, None)
    return
  lat = ((d[1] & 3) << 8) | d[2]
  rel = (d[3] << 4) | (d[4] >> 4)
  tracks[addr] = (dist, (lat - 1024 if lat & 0x200 else lat) * 0.0625, (rel - 4096 if rel & 0x800 else rel) * 0.03125, (d[1] >> 3) & 1)   # last item: NEW_TRACK, the slot now holds a different object


def decode(which, msgs, out):
  """Update dict `out` from a list of capnp CanData. `which` is 'can' or 'sendcan'."""
  for m in msgs:
    if which == "can":
      if m.src == 0:
        fn = CAN.get(m.address)
      elif m.src == 2:
        fn = STOCK.get(m.address)
      elif m.src == 1 and 0x430 <= m.address <= 0x445:
        radar_track(m.address, bytes(m.dat), out.setdefault("radar", {}))
        continue
      else:
        continue
    else:
      if m.src not in (0, 128):
        continue
      fn = SENT.get(m.address)
    if fn is None:
      continue
    d = bytes(m.dat)
    if len(d) >= 5 or (len(d) >= 4 and m.address != 0x13C):
      out.update(fn(d))


def c_to_f(c):
  return c * 1.8 + 32


class HondaOdyssey2018(Generic):
  FINGERPRINTS = ("HONDA_ODYSSEY", "HONDA ODYSSEY 2018")     # the second is openpilot's older spelling
  SERVICES = ("can", "sendcan")
  CAN_IDS = {0: set(CAN) | ADDRS, 1: set(range(0x430, 0x446)), 2: set(STOCK) | CAM_ADDRS}
  SENT_IDS = set(SENT)
  GEARS = 9
  PAGE = {
    "name": "2018 Honda Odyssey", "title": "Odyssey", "noun": "van", "acc_name": "Honda ACC",
    "gears": 9, "rpm_max": 6000, "gas_full": 128, "brake_full": 4, "brake_cmd_full": 150, "cmd_gas_full": 198,
    "has": ["rpm", "gears", "pedals", "commands", "wheels", "picture", "fuel_used", "econ", "converter", "radar", "set_whole_kmh"],
    "switches": [["cmbs_off", "Collision braking off", 1], ["vsa_off", "VSA off", 1], ["hood", "Hood open", 1], ["low_fuel", "Low fuel", 1],
                 ["park_brake", "Parking brake", 0], ["brake_hold", "Brake hold", 0], ["locked", "Doors locked", 0], ["main", "Cruise MAIN", 0],
                 ["lkas", "LKAS on", 0], ["paddle", "Paddle shift", 0], ["sport", "Sport", 0], ["snow", "SNOW", 0], ["ac", "A/C", 0],
                 ["defrost", "Rear defrost", 0], ["wipers", "Wipers", 0], ["park_lights", "Parking lights", 0]],
    "gauges": [["Engine and battery", [["coolant_f", "Engine coolant", " °F", 0, 260, 150, 220, 0], ["load", "Engine load", " %", 0, 100, 0, 100, 0],
                                       ["intake_f", "Air into engine", " °F", -20, 160, 0, 120, 0], ["volts", "Battery, engine running", " V", 11, 16, 12.4, 14.8, 1]]],
               ["Fuel, weather and service", [["fuel_pct", "Fuel level (approximate)", " %", 0, 100, 15, 100, 0], ["outside_f", "Outside air", " °F", -20, 120, 20, 100, 0],
                                              ["oil_life", "Oil life", " %", 0, 100, 15, 100, 0]]]],
    "notes": {"van": "Tire pressures, coolant and intake air were checked against the van's display and a scan tool, and engine load against a scan tool. Each tire was matched to its corner by test. Fuel level follows a scan tool's percent, compared from 10% to 95%. Turning and speeding up move the fuel around, so this is the middle reading of the last five minutes. Outside temperature reads high when parked with a warm engine. The van reports belts for the front seats only.",
              "trip": "A trip starts when the van is turned on. Mpg and fuel are approximate: they come from the engine's fuel counter, corrected by 4.5% from one tank measured at the pump.",
              "gforce": "Sideways comes from the van's own accelerometer, so a tilted road shows as a small steady push.",
              "following": "PCM_SPEED well below the van's speed is openpilot's code for \"no gas\". PCM_GAS is the most gas the van may use. Unmodified openpilot keeps it at 198, its highest."},
  }

  def __init__(self):
    self.level = FuelLevel(FUEL_FILL_RAW)
    self.now = 0.0
    self.new_trip()

  def new_trip(self):
    self.gal = 0.0
    self.fuel_raw = None

  def fuel_used(self):
    return self.gal

  def fuel_pct(self, x):
    """Fuel level as a scan tool shows it. Compared with a scan tool on three drives, from 10% to 95%."""
    raw = self.level.value()
    return None if raw is None else round(max(0.0, min(100.0, 120.3 - 0.571 * raw)))

  def read(self, w, ev, t, v, x, sw):
    self.now = t
    if w not in ("can", "sendcan"):
      return
    decode(w, getattr(ev, w), v)
    if w == "can":
      if v.get("gear") is not None:
        v["reverse"] = v["gear"] == 10
      for m in ev.can:
        if m.src == 0 and m.address in ADDRS:
          self._can(m.address, bytes(m.dat), v.get("v_ego", 0.0), x, sw)
        elif m.src == 2 and m.address in CAM_ADDRS:
          sw["lkas"] = bytes(m.dat)[0] & 1   # LKAS_HUD: LKAS_READY, follows the LKAS button

  def _can(self, a, d, v_ego, x, sw):
    if a == 0x335 and len(d) >= 4:
      # Sent as front right, front left, rear right, rear left. Each corner was proven by letting air out and
      # pumping it back, one tire at a time.
      # Kept here as front left, front right, rear left, rear right, the order the page draws them.
      # 0 is a sensor that has not reported. That tire shows a dash and the others stay.
      if any(d[:4]):
        x["tires"] = [d[i] * PSI_PER_COUNT or None for i in (1, 0, 3, 2)]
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
        sw["cmbs_off"] = (d[3] >> 7) & 1
    elif a == 0x94 and len(d) >= 4:
      # KINEMATICS. Sideways acceleration is the 10 bits at 19|10 (0.0488 m/s2 per count, offset -25.0, right
      # positive), checked against the comma's own accelerometer. The first 10 bits, which opendbc names
      # LAT_ACCEL, are really yaw rate. The page wants left turn positive, so the sign is flipped here.
      g = -((((d[2] & 0x0F) << 6) | (d[3] >> 2)) * 0.0488 - 25.0) / 9.81
      x["lat_g"] = 0.9 * x.get("lat_g", g) + 0.1 * g     # 100 Hz signal: about 0.1 s of smoothing for the g-force ball
    elif a == 0x374:
      x["headlights"] = bool((d[6] >> 6) & 1)
      sw["wiper_sw"] = (d[6] >> 4) & 3        # 0 off, 1 intermittent, 2 low, 3 high or mist
      x["dash_msg"] = dash_message(d[4])
      if d[0]:                                     # reads 0 (-40) for a moment at start-up
        x["outside_f"] = c_to_f(d[0] - 40)
    elif a == 0x405 and len(d) >= 6:   # DOORS_STATUS: every door proven by opening them one at a time in a known order
      sw["low_fuel"] = (d[0] >> 2) & 1   # low fuel light (seen once, so still a guess in the map)
      x["doors"] = {"fl": (d[4] >> 5) & 1, "fr": (d[4] >> 6) & 1, "rl": (d[4] >> 7) & 1, "rr": d[5] & 1, "tail": (d[5] >> 1) & 1}
    elif a == 0x305 and len(d) >= 2:   # SEATBELT_STATUS: front seats only, the van reports nothing for the rear rows
      belt = lambda latched, unlatched: "buckled" if latched else "unbuckled" if unlatched else None
      x["belts"] = {"driver": belt((d[1] >> 5) & 1, (d[1] >> 4) & 1), "pass": belt((d[1] >> 3) & 1, (d[1] >> 2) & 1),
                    "pass_seated": bool((d[1] >> 7) & 1)}    # passenger airbag on = someone is in the seat
    elif a == 0x37B and len(d) >= 5:   # STALK_STATUS_2
      x["lights"] = {"low": (d[4] >> 3) & 1, "high": (d[4] >> 2) & 1, "park": (d[4] >> 4) & 1}
      sw.update(defrost=(d[2] >> 5) & 1, wiping=d[2] & 1, park_lights=(d[4] >> 4) & 1)
    else:
      self._switches(a, d, v_ego, x, sw)

  def _switches(self, a, d, v_ego, x, sw):
    """Switches, modes and warning lights. Bit positions were proven with the van parked, one switch at a time."""
    if a == 0x326 and len(d) >= 4:      # SCM_FEEDBACK
      sw.update(park_brake=(d[3] >> 5) & 1, main=(d[3] >> 4) & 1)
      self.level.add(self.now, d[1], v_ego)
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
      x["load"] = d[0] / 2.55
    elif a == 0x371 and len(d) >= 7:    # AC_LOAD: 0 when the compressor is off
      sw["compressor"] = int(d[6] > 0)
    elif a == 0x454 and len(d) >= 1:    # MAINTENANCE_MINDER
      if d[0] <= 100:
        x["oil_life"] = d[0]
