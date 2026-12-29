"""Run with:  python -m unittest discover tests      (needs pycapnp and zstandard, nothing else)"""
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import zstandard

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "dashboard"), str(ROOT / "tools")]
import make_sample  # noqa: E402
import privacy_check  # noqa: E402
import server  # noqa: E402
from state import SERVICES, State  # noqa: E402
from van import Van  # noqa: E402
import vehicles  # noqa: E402
from vehicles.generic import Generic  # noqa: E402
from vehicles.honda_odyssey_2018 import STOCK, HondaOdyssey2018  # noqa: E402

SAMPLES = sorted(p.parent for p in (ROOT / "sample").glob("*/1--0"))
VIN = "1HGCM82633A004352"      # the textbook example VIN, not a real owner's
COMMA = "0123456789abcdef"


def raw_drive(folder):
  """A tiny drive in openpilot's own format with secrets planted in it."""
  log = server.load_schema()
  data = bytearray()

  def add(t, w, n=None, fill=None):
    m = log.Event.new_message()
    m.logMonoTime = int((5000 + t) * 1e9)
    fill(m.init(w, n) if n else m.init(w))
    data.extend(m.to_bytes())
  def params(c):
    c.carVin, c.carFingerprint, c.openpilotLongitudinalControl = VIN, "HONDA_ODYSSEY", True
  add(0, "carParams", None, params)
  add(0, "initData", None, lambda c: setattr(c, "dongleId", COMMA))
  for i in range(200):
    t = i / 10
    def car(c):
      c.vEgo, c.steeringAngleDeg = 25.0, 5.0
    def can(msgs):
      gear = 8 if 5 < t < 8 else 9
      for c, (a, s, d) in zip(msgs, [(0x17C, 0, bytes([0, 0, 6, 64, 0, 0, 0, 0])), (0x1A3, 0, bytes([0, gear, 0, 0, 4, 0, 0, 0])),
                                     (0x40C, 0, VIN[:8].encode()), (0x516, 0, bytes([2, 250, 240, 0, 0, 0, 0, 0])), (0x510, 1, b"UNITCODE")]):
        c.address, c.src, c.dat = a, s, d
    def gps(g):
      g.hasFix, g.latitude, g.longitude, g.unixTimestampMillis = True, 12.34567, 23.45678, 1700000000000
    add(t, "carState", None, car)
    add(t, "can", 5, can)
    add(t, "gpsLocationExternal", None, gps)
  p = Path(folder) / "0000012a--x" / "0000012a--x--0"
  p.mkdir(parents=True)
  (p / "rlog.zst").write_bytes(zstandard.compress(bytes(data)))
  return p.parent


def play(folder):
  st, best = State(), {}
  for ev in make_sample.events(server.find_logs([folder]), server.load_schema()):
    st.ingest(ev)
    if ev.which() == "carState":
      best.update({k: x for k, x in st.frame().items() if x is not None})
  st.seen = best      # every value that showed up at any time
  return st


class Dashboard(unittest.TestCase):
  def test_samples_play_without_errors(self):
    self.assertTrue(SAMPLES, "no sample drives")
    for s in SAMPLES:
      with self.subTest(s.name):
        st = play(s)
        f = st.seen
        self.assertEqual(st.errors, {})
        self.assertIsInstance(st.car, HondaOdyssey2018)
        for k in ("mph", "gear", "rpm", "steer_deg", "odo", "heading", "wheels"):
          self.assertIsNotNone(f[k], k)
        json.dumps([st.frame(), st.van.report(st.v), st.cam.report()])

  def test_empty_message_of_every_kind(self):
    st, log = State(), server.load_schema()
    for s in SERVICES:
      m = log.Event.new_message()
      m.logMonoTime = 10**9
      m.init(s, 1) if s in ("can", "sendcan") else m.init(s)
      st.ingest(m.as_reader())
    st.frame()
    self.assertEqual(st.errors, {})

  def test_listen_only(self):
    """Nothing in the program that runs on the comma may publish, send to the car or change a setting."""
    bad = re.compile(r"pub_sock|PubMaster|PubSocket|\.send\(.*sendcan|Params\(|put_bool|can_send|/data/params")
    for f in (ROOT / "dashboard").rglob("*.py"):
      self.assertIsNone(bad.search(f.read_text()), f.name)

  def test_web_server(self):
    src = server.Replay(server.find_logs([SAMPLES[0]]))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(src, server.Hub(src)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    try:
      for path in ("/", "/phone", "/info", "/van", "/overlay"):
        self.assertEqual(urllib.request.urlopen(base + path, timeout=5).status, 200, path)
      with self.assertRaises(urllib.error.HTTPError):
        urllib.request.urlopen(base + "/../server.py", timeout=5)
    finally:
      srv.shutdown()
      srv.server_close()

  def test_live_has_no_controls(self):
    self.assertFalse(server.Live.control(None, {"cmd": ["pause"]}))


class HondaSignals(unittest.TestCase):
  """Messages as this van sends them, for signals the sample drives may not show changing."""

  def van(self, *msgs):
    log = server.load_schema()
    m = log.Event.new_message()
    for c, (a, s, d) in zip(m.init("can", len(msgs)), msgs):
      c.address, c.src, c.dat = a, s, bytes(d)
    van = Van(HondaOdyssey2018())
    van.car.read("can", m.as_reader(), 1.0, {}, van.x, van.sw)
    return van.report({})

  def test_switches(self):
    r = self.van((0x33D, 2, [1, 0, 0, 0, 0]), (0x33D, 0, [0, 0, 0, 0, 0]), (0x1A3, 0, [0, 0x78, 0, 0, 4, 0, 0, 0]), (0x389, 0, [128, 0, 0, 0, 0, 0, 0, 0]))
    self.assertEqual((r["sw"]["lkas"], r["sw"]["paddle"], r["load"]), (1, 7, 50))
    r = self.van((0x1A3, 0, [0, 0x78, 0, 0, 4, 0, 0, 0]), (0x1A3, 0, [0, 0xE8, 0, 0, 4, 0, 0, 0]))   # 14 = press refused
    self.assertEqual(r["sw"]["paddle"], 7)

  def test_dash_message(self):
    for code, text in ((0, None), (113, "low tire pressure"), (161, "door open?"), (200, "code 200")):
      self.assertEqual(self.van((0x374, 0, [60, 0, 0, 0, code, 0, 0, 0]))["dash_msg"], text)

  def fuel(self, car, t0, seconds, raw, mph=0.0, hz=10):
    log = server.load_schema()
    for i in range(int(seconds * hz)):
      t = t0 + i / hz
      m = log.Event.new_message()
      c = m.init("can", 1)[0]
      c.address, c.src, c.dat = 0x326, 0, bytes([0, raw(t) if callable(raw) else raw, 0, 0, 0, 0, 0, 0])
      car.read("can", m.as_reader(), t, {"v_ego": mph / 2.237}, {}, {})
    return car.fuel_pct({})

  def test_fuel_level(self):
    pct = lambda raw: {140: 40, 60: 86}[raw]
    for hz in (10, 3):                                                     # replay and live read at different rates
      van = HondaOdyssey2018()
      self.assertIsNone(self.fuel(van, 0, 3, 140, hz=hz))
      self.assertEqual(self.fuel(van, 3, 5, 140, hz=hz), pct(140))         # soon after starting
      self.fuel(van, 8, 400, 140, 60, hz)
      self.assertEqual(self.fuel(van, 408, 60, 165, 60, hz), pct(140))     # one long bend
      self.assertEqual(self.fuel(van, 470, 30, 170, 0, hz), pct(140))      # stopped on a slope: not a fill-up
      self.assertEqual(self.fuel(van, 900, 8, 30, 0, hz), 100)             # off for a while, filled up
    van = HondaOdyssey2018()
    self.fuel(van, 0, 300, 140, 60)
    self.assertEqual(self.fuel(van, 300, 45, 60), pct(60))                 # filled up with the van left on

  def test_limits(self):
    from limits import LIMITS, check, sane
    self.assertEqual(check({"mph": 65.0, "rpm": 0, "gear": 10, "who": "openpilot", "lead": False}), {"mph": 65.0, "rpm": 0, "gear": 10, "who": "openpilot", "lead": False})
    self.assertEqual(check({"mph": 900.0, "rpm": 65535, "gear": 15, "outside_f": -40.0, "a_ego": float("nan"), "alt_ft": float("inf"), "comma": {"max_f": float("nan")}}),
                     {"mph": None, "rpm": None, "gear": None, "outside_f": None, "a_ego": None, "alt_ft": None, "comma": {"max_f": None}})
    self.assertEqual(sane("tires_psi", [35.0, None, 99.0, 0.5]), [35.0, None, None, 0.5])     # each tire by itself
    self.assertIsNone(sane("wheels", [60.0, 60.0, 60.0, 327.0]))
    st = State(car=("HONDA_ODYSSEY", True))
    self.assertEqual([k for k in LIMITS if k not in {**st.frame(), **st.van.report(st.v)}], [])    # every name is one the pages get

  def test_wheel_spin_is_not_a_record(self):
    van = Van(HondaOdyssey2018())
    def drive(t, a, wheels):
      van._drive(t, {"v_ego": 3.0, "a_ego": a, "wheels": wheels})
    van.x["lat_g"] = 0.1
    drive(1.0, 2.0, [7, 8, 7, 8])
    drive(1.1, 9.2, [20, 7, 7, 7])        # the front left wheel spins
    drive(1.6, -7.0, [8, 7, 7, 7])        # and grips again
    self.assertAlmostEqual(van.gmax["gas"], 2.0 / 9.81)
    self.assertEqual(van.gmax["brake"], 0.0)
    drive(4.0, -3.0, [7, 7, 7, 7])
    self.assertAlmostEqual(van.gmax["brake"], 3.0 / 9.81)

  def test_tire_without_reading(self):
    x = self.van((0x335, 0, [100, 0, 100, 100, 0, 0, 0, 0]))
    self.assertEqual([p is None for p in x["tires_psi"]], [True, False, False, False])

  def test_distance_bars(self):
    for raw, bars in ((0x40, 1), (0x80, 2), (0xC0, 3), (0, 4)):
      self.assertEqual(STOCK[0x30C](bytes([0, 0, 0, 0, 0, raw, 0, 0]))["acc_bars"], bars)


class Cars(unittest.TestCase):
  def test_pick(self):
    self.assertIs(vehicles.pick("HONDA_ODYSSEY"), HondaOdyssey2018)
    for other in ("HONDA_ODYSSEY_TWN", "TOYOTA_COROLLA_TSS2", "MOCK", "", None):
      self.assertIs(vehicles.pick(other), Generic)

  def test_every_car_file_is_complete(self):
    for c in vehicles.ALL:
      with self.subTest(c.__name__):
        self.assertEqual(set(c.PAGE), set(Generic.PAGE))
        self.assertEqual(c.PAGE["gears"], c.GEARS)
        need = {"rpm": ["rpm_max"], "gears": ["gears"], "pedals": ["gas_full", "brake_full", "brake_cmd_full"], "commands": ["cmd_gas_full"]}
        for part, scales in need.items():
          for s in scales if part in c.PAGE["has"] else []:
            self.assertTrue(c.PAGE[s], s)
        json.dumps(c.PAGE)

  def event(self, w, t, fill=lambda m: None):
    m = server.load_schema().Event.new_message()
    m.logMonoTime = int(t * 1e9)
    fill(m.init(w))
    return m.as_reader()

  def other_car(self, op_long):
    st = State()
    def params(c):
      c.carFingerprint, c.openpilotLongitudinalControl = "TOYOTA_COROLLA_TSS2", op_long
    def car(c):
      c.vEgo, c.gearShifter, c.parkingBrake, c.cruiseState.enabled = 20.0, "drive", True, True
    def turn(d):
      d.angularVelocityDevice.z, d.angularVelocityDevice.valid = 0.1, True      # to the right
    def radar(r):
      p = r.init("points", 1)[0]
      p.trackId, p.dRel, p.yRel, p.vRel = 7, 30.0, 2.0, -1.0                     # 2 m to the left
    def control(c):
      c.enabled, c.latActive, c.longActive, c.actuators.accel = True, True, op_long, 0.5
    st.ingest(self.event("carParams", 10, params))
    for i in range(10):
      for w, f in (("carControl", control), ("carState", car), ("deviceMotion", turn), ("radarTracks", radar)):
        st.ingest(self.event(w, 10 + i / 10, f))
      st.frame()       # the pages get ten a second, and a radar object has to last a few of them
    self.assertEqual(st.errors, {})
    return st

  def test_car_without_a_file(self):
    st = self.other_car(True)
    f, r = st.frame(), st.van.report(st.v)
    self.assertEqual((f["gear"], f["gear_text"], f["who"], f["override"], f["accel_cmd"]), (None, "D", "openpilot", False, 0.5))
    self.assertAlmostEqual(f["lat_g"], -0.204, 3)
    self.assertEqual(f["radar"], [[-6.6, 98, -2.2]])
    self.assertEqual((r["sw"]["park_brake"], r["trip"]["gal"], r["trip"]["mpg"]), (1, None, None))

  def test_new_gauge_needs_only_the_car_file(self):
    class Mine(Generic):
      PAGE = {**Generic.PAGE, "gauges": [["Mine", [["oil_psi", "Oil pressure", " psi", 0, 100, 20, 80, 1]]]]}
    van = Van(Mine())
    self.assertIsNone(van.report({})["oil_psi"])
    van.x["oil_psi"] = 41.26
    self.assertEqual(van.report({})["oil_psi"], 41.3)

  def test_openpilot_only_steers(self):
    f = self.other_car(False).frame()
    self.assertEqual((f["who"], f["override"], f["op_long"], f["accel_cmd"], f["plan_mph"]), ("openpilot", False, False, None, None))

  def test_honda_messages_mean_nothing_on_another_car(self):
    st = self.other_car(True)
    m = server.load_schema().Event.new_message()
    m.logMonoTime = 12 * 10**9
    c = m.init("can", 1)[0]
    c.address, c.src, c.dat = 0x17C, 0, bytes([0, 0, 6, 64, 0, 0, 0, 0])
    st.ingest(m.as_reader())
    self.assertIsNone(st.frame()["rpm"])

  def test_live_learns_the_car(self):
    """Before openpilot has said which car it is, live mode reads only the common messages. After that it adds the car's own, once."""
    subs, box = [], {}
    class Messaging:
      @staticmethod
      def sub_sock(name, conflate=False):
        subs.append(name)
        return name
      @staticmethod
      def drain_sock(sock):
        return box.pop(sock, [])
    old, mods = server.CAR, {k: sys.modules.get(k) for k in ("cereal", "cereal.messaging")}
    with tempfile.TemporaryDirectory() as d:
      try:
        server.CAR = Path(d) / "car.json"
        sys.modules["cereal"] = type("m", (), {"messaging": Messaging})
        live = server.Live()
        self.assertIsInstance(live.state.car, Generic)
        self.assertNotIn("can", subs)
        live.state.ingest(self.event("carParams", 1, lambda c: setattr(c, "carFingerprint", "HONDA_ODYSSEY")))
        live._car()
        live._car()
        self.assertEqual((subs.count("can"), subs.count("sendcan"), subs.count("radarTracks")), (1, 1, 0))
        self.assertIsInstance(server.Live().state.car, HondaOdyssey2018)        # remembered for the next start
        live.state.ingest(self.event("carParams", 2, lambda c: setattr(c, "carFingerprint", "MOCK")))
        live._car()
        self.assertIn("HONDA_ODYSSEY", server.CAR.read_text())                  # one drive openpilot could not place does not overwrite it
      finally:
        server.CAR = old
        for k, m in mods.items():
          sys.modules.pop(k, None) if m is None else sys.modules.__setitem__(k, m)


class Privacy(unittest.TestCase):
  def test_scrubber_leaves_secrets_behind(self):
    with tempfile.TemporaryDirectory() as d:
      out = Path(d) / "out"
      make_sample.make(server.find_logs([raw_drive(d)]), 2, 15, out)
      f = out / "1--0" / "rlog.zst"
      with zstandard.ZstdDecompressor().stream_reader(f.read_bytes()) as r:
        data = r.read()
      for secret in (VIN.encode(), VIN[:8].encode(), COMMA.encode(), b"UNITCODE"):
        self.assertNotIn(secret, data)
      self.assertEqual(list(privacy_check.drive_problems(f, "x")), [])
      st = play(out)
      self.assertEqual(sum(1 for _, s in st.shifts if s < 0), 1)   # the drive itself is still there

  def test_check_catches_a_raw_drive(self):
    with tempfile.TemporaryDirectory() as d:
      f = next(raw_drive(d).rglob("rlog.zst"))
      found = " ".join(privacy_check.drive_problems(f, "x"))
      for word in ("carParams", "GPS", "odometer", "0x40c"):
        self.assertIn(word, found)

  def test_check_catches_a_vin_beside_the_model(self):
    log = server.load_schema()
    with tempfile.TemporaryDirectory() as d:
      f = Path(d) / "rlog.zst"
      for vin, problems in (("", 0), (VIN, 1)):
        m = log.Event.new_message()
        c = m.init("carParams")
        c.carFingerprint = "HONDA_ODYSSEY"
        if vin:
          c.carVin = vin
        f.write_bytes(zstandard.compress(m.to_bytes()))
        self.assertEqual(len(list(privacy_check.drive_problems(f, "x"))), problems)

  def test_check_catches_text(self):
    text = f"{VIN}\n{COMMA}\nme@example.org\n/Users/someone/x\n192.168.1.20\n12.345678, -98.765432\nour street"
    self.assertEqual(len(list(privacy_check.text_problems("x", text, ["street"]))), 7)

  def test_repo_is_clean(self):
    self.assertEqual(privacy_check.check(), [])


if __name__ == "__main__":
  unittest.main()
