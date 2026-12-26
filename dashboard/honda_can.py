"""Raw CAN decoders for the 2018 Odyssey (Honda Nidec), shared by replay and live modes.

Signal positions start from comma's opendbc (big-endian) and are corrected where this van differs. The full map, with
how each signal was checked: https://github.com/Swieter/honda-odyssey-2018-can
Pure functions only: nothing here sends anything.
"""
KPH_TO_MS = 1 / 3.6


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

CAN_ADDRS = set(CAN) | set(STOCK)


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
