#!/usr/bin/env python3
"""Make a drive safe to share: copy out only what the dashboard shows, and replace what gives a person away.

  python tools/make_sample.py scan  logs/<drive> [more drives]             list the minutes worth sharing
  python tools/make_sample.py make  logs/<drive> --start 300 --seconds 180 --out sample/sample-drive

A raw openpilot drive holds the VIN, GPS position, odometer, the comma's ID and more. This does not try to find and
delete those. It builds a new file and copies across a short list of values (KEEP) and car messages (the ones the
dashboard decodes). Anything not on the list is left behind, including anything a later openpilot adds.

Made up in the copy: the GPS track (a wandering line in the middle of the Atlantic, driven at the real speed), the
odometer (starts at 12,345 miles) and the clock (starts at zero). Video is never copied.
"""
import argparse
import math
import sys
from pathlib import Path

import zstandard

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dashboard"))
from server import find_logs, load_schema  # noqa: E402
from state import State  # noqa: E402
from vehicles import ALL, pick  # noqa: E402

# service -> values copied. A dot goes down a level. (GPS is not here: it is made up below.)
KEEP = {
  "carState": ["vEgo", "aEgo", "vCruise", "gasPressed", "brakePressed", "cruiseState.enabled", "doorOpen", "seatbeltUnlatched",
               "leftBlinker", "rightBlinker", "steeringAngleDeg", "steeringPressed", "gearShifter", "parkingBrake", "brakeHoldActive", "espDisabled",
               "cruiseState.available", "leftBlindspot", "rightBlindspot", "fuelGauge"],
  "carParams": ["carFingerprint", "openpilotLongitudinalControl"],     # which car it is. The VIN is in here too and stays behind.
  "carControl": ["enabled", "latActive", "longActive", "actuators.accel"],
  "longitudinalPlan": ["aTarget", "longitudinalPlanSource"],
  "radarState": ["leadOne.present", "leadOne.dRel", "leadOne.yRel", "leadOne.vRel", "leadOne.vLead"],
  "selfdriveState": ["alertText1", "alertText2", "alertStatus", "personality"],
  "deviceState": ["maxTempC", "freeSpacePercent", "thermalStatus", "cpuUsagePercent", "memoryUsagePercent", "fanSpeedPercentDesired"],
  "peripheralState": ["voltage", "fanSpeedRpm"],
  "modelV2": ["position.x", "position.y", "position.z", "laneLineProbs"],     # laneLines and roadEdges are lists: see model()
  "extrinsicsCalibration": ["rpyCalib", "calStatus", "height"],
  "narrowRoadCameraState": ["sensor"],
  "deviceMotion": ["angularVelocityDevice.z", "angularVelocityDevice.valid"],
}
EVERY = {"modelV2": 4, "narrowRoadCameraState": 20, "carState": 2, "carControl": 2}   # keep 1 in N: smaller file, looks the same

ODO = 0x516                      # odometer: rewritten
NEVER = {0x40C, 0x510}           # VIN; an ID-like code from the radar. Not decoded by the dashboard, refused here as well


def can_keep(cars):
  """{bus: message ids} the dashboard reads on these cars, minus the ones that identify a car."""
  return {bus: set().union(*(c.CAN_IDS.get(bus, set()) for c in cars)) - {ODO} - NEVER for bus in {b for c in cars for b in c.CAN_IDS}}


CAN_KEEP = can_keep(ALL)         # for tools/privacy_check.py: what a sample of any mapped car may hold
SEND_KEEP = set().union(*(c.SENT_IDS for c in ALL))
START_MILES = 12345.0
LAT0, LON0 = 30.0, -40.0         # open ocean


def copy(src, dst, path):
  *up, leaf = path.split(".")
  for p in up:
    src, dst = getattr(src, p), getattr(dst, p)
  v = getattr(src, leaf)
  setattr(dst, leaf, list(v) if hasattr(v, "__len__") and not isinstance(v, (str, bytes)) else str(v) if type(v).__name__ == "_DynamicEnum" else v)


def model(src, dst):
  for name in ("laneLines", "roadEdges"):
    lines = getattr(src, name)
    out = dst.init(name, len(lines))
    for a, b in zip(lines, out):
      b.x, b.y, b.z = list(a.x), list(a.y), list(a.z)


def which_car(files, log):
  """(openpilot's name for the car, does openpilot do gas and brake). openpilot logs it at least once a minute."""
  for ev in events(files, log):
    if ev.which() == "carParams":
      return ev.carParams.carFingerprint, ev.carParams.openpilotLongitudinalControl
  return "", True


class MadeUp:
  """GPS and odometer that move at the speed of the real drive but say nothing about where or which car."""

  def __init__(self):
    self.lat, self.lon, self.miles, self.last = LAT0, LON0, START_MILES, None

  def step(self, t, v):
    dt = 0.0 if self.last is None else max(0.0, min(1.0, t - self.last))
    self.last = t
    self.heading = (60 + 35 * math.sin(t / 23) + 20 * math.sin(t / 9)) % 360    # nothing to do with the real road
    m = v * dt
    self.lat += m * math.cos(math.radians(self.heading)) / 111320
    self.lon += m * math.sin(math.radians(self.heading)) / (111320 * math.cos(math.radians(self.lat)))
    self.miles += m / 1609.344


def events(files, log):
  """Every event of the drive in order, one segment at a time."""
  for f in files:
    data = f.read_bytes()
    if data[:4] == b"\x28\xb5\x2f\xfd":
      with zstandard.ZstdDecompressor().stream_reader(data) as r:
        data = r.read()
    elif f.suffix == ".bz2":
      import bz2
      data = bz2.decompress(data)
    try:
      evs = list(log.Event.read_multiple_bytes(data))
    except Exception as e:  # noqa: BLE001  (a drive can end mid-write)
      print(f"{f}: {e}", file=sys.stderr)
      continue
    yield from sorted(evs, key=lambda e: e.logMonoTime)


def make(files, start, seconds, out):
  log = load_schema()
  fake, first, n, count, kept = MadeUp(), None, 0, {}, {}
  v, next_gps, next_odo = 0.0, 0.0, 0.0
  data = bytearray()
  car_id = which_car(files, log)
  car = pick(car_id[0])
  ids, sent = can_keep([car]), car.SENT_IDS - NEVER

  def new(t):
    m = log.Event.new_message()
    m.logMonoTime = int((t + 1.0) * 1e9)
    m.valid = True
    return m

  def put(m, w):
    data.extend(m.to_bytes())
    kept[w] = kept.get(w, 0) + 1

  m = new(0)                       # first, so the right car file is in place from the start
  cp = m.init("carParams")
  cp.carFingerprint, cp.openpilotLongitudinalControl = car_id
  put(m, "carParams")
  for ev in events(files, log):
    if first is None:
      first = ev.logMonoTime * 1e-9
    t = ev.logMonoTime * 1e-9 - first - start
    if t >= seconds:
      break
    if t < 0:
      continue
    w = ev.which()
    count[w] = count.get(w, 0) + 1
    if w == "carState":
      v = ev.carState.vEgo
      fake.step(t, v)
      if t >= next_gps:
        next_gps = t + 0.2
        m = new(t)
        g = m.init("gpsLocationExternal")
        g.hasFix, g.latitude, g.longitude, g.altitude = True, fake.lat, fake.lon, 100.0
        g.bearingDeg, g.speed, g.horizontalAccuracy = fake.heading, v, 1.0
        put(m, "gpsLocationExternal")
      if t >= next_odo:
        next_odo = t + 1.0
        km = int(fake.miles * 1.609344)
        m = new(t)
        c = m.init("can", 1)[0]
        c.address, c.src, c.dat = ODO, 0, bytes([km >> 16 & 255, km >> 8 & 255, km & 255, 0, 0, 0, 0, 0])
        put(m, "can")
    if w in ("can", "sendcan"):
      src = getattr(ev, w)
      msgs = [(c.address, c.src, bytes(c.dat)) for c in src
              if (c.address in ids.get(c.src, ()) if w == "can" else c.src in (0, 128) and c.address in sent)]
      if msgs:
        m = new(t)
        for c, (a, s, d) in zip(m.init(w, len(msgs)), msgs):
          c.address, c.src, c.dat = a, s, d
        put(m, w)
      continue
    if w == "radarTracks" and w in car.SERVICES:
      m = new(t)
      for a, b in zip(ev.radarTracks.points, m.init(w).init("points", len(ev.radarTracks.points))):
        b.trackId, b.dRel, b.yRel, b.vRel = a.trackId, a.dRel, a.yRel, a.vRel
      put(m, w)
    if w not in KEEP or w == "carParams" or (w == "deviceMotion" and w not in car.SERVICES) or count[w] % EVERY.get(w, 1):
      continue
    m = new(t)
    dst, src = m.init(w), getattr(ev, w)
    for path in KEEP[w]:
      copy(src, dst, path)
    if w == "modelV2":
      model(src, dst)
    put(m, w)
    n += 1
  if not n:
    raise SystemExit("nothing in that part of the drive")
  dest = Path(out) / "1--0"
  dest.mkdir(parents=True, exist_ok=True)
  f = dest / "rlog.zst"
  f.write_bytes(zstandard.ZstdCompressor(level=19).compress(bytes(data)))
  print(f"{f}: {f.stat().st_size / 1e6:.1f} MB, {seconds:.0f} s")
  for w in sorted(kept):
    print(f"  {w:24} {kept[w]}")
  print("Look at it in replay, then run tools/privacy_check.py before sharing it.")


def scan(paths, window=60):
  """One line a minute: what happens in it, so a good stretch is easy to pick."""
  log = load_schema()
  print("start_s  mph  openpilot  following  downshifts  most_steering_deg  most_brake  braking_s")
  for p in paths:
    files = find_logs([p])
    print(f"# {Path(p).name}")
    st, first, row, cur, nshift = State(), None, None, 0, 0

    def show():
      if row and row["n"]:
        r, k = row, row["n"]
        print(f"{cur * window:7d} {r['v'] / k * 2.237:4.0f} {r['op'] / k:9.0%} {r['fol'] / k:10.0%} {r['down']:11d} {r['steer']:18.0f} {r['brake']:11.1f} {r['auto'] / k * window:10.1f}")
    for ev in events(files, log):
      if first is None:
        first = ev.logMonoTime * 1e-9
      i = max(cur, int((ev.logMonoTime * 1e-9 - first) // window))   # log files overlap a little: never step back
      if row is None or i != cur:
        show()
        cur, row = i, {"n": 0, "v": 0.0, "op": 0, "fol": 0, "down": 0, "steer": 0.0, "brake": 0.0, "auto": 0}
      w = ev.which()
      if w not in ("carParams", "carState", "carControl", "longitudinalPlan", "radarState", "can", "sendcan"):
        continue
      st.ingest(ev)
      while nshift < len(st.shifts):
        row["down"] += st.shifts[nshift][1] < 0
        nshift += 1
      if w == "carState":
        s = st.v
        row["n"] += 1
        row["v"] += s["v_ego"]
        op = bool(s.get("long_active"))
        row["op"] += op
        row["fol"] += op and bool(s.get("lead")) and str(s.get("plan_source", "")).startswith("lead")
        row["steer"] = max(row["steer"], abs(s.get("steer_deg", 0.0)))
        row["brake"] = max(row["brake"], s.get("brake_user") or 0.0)
        row["auto"] += op and (s.get("op_brake") or 0) > 0
    show()


def main():
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  sub = ap.add_subparsers(dest="cmd", required=True)
  s = sub.add_parser("scan")
  s.add_argument("paths", nargs="+")
  m = sub.add_parser("make")
  m.add_argument("paths", nargs="+")
  m.add_argument("--start", type=float, default=0.0, help="seconds into the drive. Pick a stretch well away from home.")
  m.add_argument("--seconds", type=float, default=180.0)
  m.add_argument("--out", required=True)
  a = ap.parse_args()
  if a.cmd == "scan":
    scan(a.paths)
  else:
    make(find_logs(a.paths), a.start, a.seconds, a.out)


if __name__ == "__main__":
  main()
