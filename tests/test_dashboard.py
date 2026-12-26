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
from honda_can import STOCK  # noqa: E402
from state import SERVICES, State  # noqa: E402
from van import Van  # noqa: E402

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
  add(0, "carParams", None, lambda c: setattr(c, "carVin", VIN))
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
    for f in (ROOT / "dashboard").glob("*.py"):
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
    van = Van()
    van.ingest("can", m.as_reader(), 1.0, {})
    return van.report({})

  def test_switches(self):
    r = self.van((0x33D, 2, [1, 0, 0, 0, 0]), (0x33D, 0, [0, 0, 0, 0, 0]), (0x1A3, 0, [0, 0x78, 0, 0, 4, 0, 0, 0]), (0x389, 0, [128, 0, 0, 0, 0, 0, 0, 0]))
    self.assertEqual((r["sw"]["lkas"], r["sw"]["paddle"], r["load"]), (1, 7, 50))
    r = self.van((0x1A3, 0, [0, 0x78, 0, 0, 4, 0, 0, 0]), (0x1A3, 0, [0, 0xE8, 0, 0, 4, 0, 0, 0]))   # 14 = press refused
    self.assertEqual(r["sw"]["paddle"], 7)

  def test_dash_message(self):
    for code, text in ((0, None), (113, "low tire pressure"), (161, "door open?"), (200, "code 200")):
      self.assertEqual(self.van((0x374, 0, [60, 0, 0, 0, code, 0, 0, 0]))["dash_msg"], text)

  def fuel(self, van, t0, seconds, raw, mph=0.0, hz=10):
    log = server.load_schema()
    for i in range(int(seconds * hz)):
      t = t0 + i / hz
      m = log.Event.new_message()
      c = m.init("can", 1)[0]
      c.address, c.src, c.dat = 0x326, 0, bytes([0, raw(t) if callable(raw) else raw, 0, 0, 0, 0, 0, 0])
      van._drive(t, {"v_ego": mph / 2.237})
      van.ingest("can", m.as_reader(), t, {})
    return van._fuel_pct()

  def test_fuel_level(self):
    pct = lambda raw: round((1 - 0.122 * (raw - 53) / 19.5) * 100)
    for hz in (10, 3):                                                     # replay and live read at different rates
      van = Van()
      self.assertIsNone(self.fuel(van, 0, 3, 140, hz=hz))
      self.assertEqual(self.fuel(van, 3, 5, 140, hz=hz), pct(140))         # soon after starting
      self.fuel(van, 8, 400, 140, 60, hz)
      self.assertEqual(self.fuel(van, 408, 60, 165, 60, hz), pct(140))     # one long bend
      self.assertEqual(self.fuel(van, 470, 30, 170, 0, hz), pct(140))      # stopped on a slope: not a fill-up
      self.assertEqual(self.fuel(van, 900, 8, 30, 0, hz), 100)             # off for a while, filled up
    van = Van()
    self.fuel(van, 0, 300, 140, 60)
    self.assertEqual(self.fuel(van, 300, 45, 60), pct(60))                 # filled up with the van left on

  def test_distance_bars(self):
    for raw, bars in ((0x40, 1), (0x80, 2), (0xC0, 3), (0, 4)):
      self.assertEqual(STOCK[0x30C](bytes([0, 0, 0, 0, 0, raw, 0, 0]))["acc_bars"], bars)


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

  def test_check_catches_text(self):
    text = f"{VIN}\n{COMMA}\nme@example.org\n/Users/someone/x\n192.168.1.20\n12.345678, -98.765432\nour street"
    self.assertEqual(len(list(privacy_check.text_problems("x", text, ["street"]))), 7)

  def test_repo_is_clean(self):
    self.assertEqual(privacy_check.check(), [])


if __name__ == "__main__":
  unittest.main()
