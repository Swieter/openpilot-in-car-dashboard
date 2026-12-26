#!/usr/bin/env python3
"""
In-car openpilot dashboard: a read-only web page showing what openpilot and the car are doing.

  Replay a recorded drive (on any computer):
    python dashboard/server.py replay                      plays the sample drive that comes with this repo
    python dashboard/server.py replay logs/<drive folder> [--speed 2] [--start 300]
    then open http://localhost:8099 (iPad page) or http://localhost:8099/phone

  Live, on the comma (device/install.sh sets this up):
    python3 /data/dashboard/server.py live
    then on an iPad or phone joined to the comma's hotspot open http://192.168.43.1:8099

Read-only by design: it only subscribes to openpilot messages or reads log files. It never
publishes a message, never sends CAN, and never writes openpilot params.
Standard library + pycapnp (+ zstandard for .zst logs) only.
"""
import argparse
import bz2
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HERE = Path(__file__).resolve().parent
SAMPLE = HERE.parent / "sample" / "highway"
sys.path.insert(0, str(HERE))
from overlay import CAM_EVENTS, CAM_SERVICES  # noqa: E402
from state import BASE_SERVICES, SERVICES, State  # noqa: E402
import video  # noqa: E402

PAGE = HERE / "index.html"
PHONE = HERE / "phone.html"
MARKS = HERE / "bookmarks.csv"     # the phone page's Bookmark button: the dashboard's own notes, never sent to openpilot
CAR = HERE / "car.json"            # live: the car this comma was last in, so the pages are right before the car is next on
MARKS_HEAD = "wall_time,log_mono_s,drive_s,label,who,mph,set_mph,gear,source\n"
MARK_LABELS = ("mark", "good", "van", "bad")   # one tap. The page offers mark and good; van and bad are from earlier versions and still count in an old file
# optional taps afterwards that say what a mark or a van event was; each is its own line (see save_mark)
MARK_DETAILS = ("surge", "slow", "too_close", "too_far", "brake", "other",
                "model", "blind_spot", "high_beams", "washer", "ac", "dash_light", "van_other",
                "wipers", "warning_light")     # the last two were offered for one evening; still accepted
marks_lock = threading.Lock()


def save_mark(src, label, at=None):
  """One line per press. log_mono_s is the log clock (logMonoTime), which is what finds the moment in the rlog.
  A detail (second tap) is its own line carrying the log_mono_s of the mark it describes, so the file is only ever
  appended to and the two lines pair up by that number."""
  with src.lock:
    st = src.state
    f = st.history[-1] if st.history else {}
    row = [time.strftime("%Y-%m-%dT%H:%M:%S%z"), f"{st.t:.2f}" if at is None else f"{at:.2f}", f"{f.get('t', 0):.1f}", label, f.get("who") or f.get("mode") or "",
           "" if f.get("mph") is None else f"{f['mph']:.1f}", "" if f.get("set_mph") is None else f"{f['set_mph']:.0f}",
           "" if f.get("gear") is None else str(f["gear"]), type(src).__name__.lower()]
  path = MARKS if row[-1] == "live" else MARKS.with_name("bookmarks-replay.csv")   # practice presses never mix with real ones
  with marks_lock:
    new = not path.exists()
    with open(path, "a") as fh:
      if new:
        fh.write(MARKS_HEAD)
      fh.write(",".join(row) + "\n")
    n = sum(1 for ln in open(path) if ln.split(",")[3:4] and ln.split(",")[3] in MARK_LABELS)   # marks, not counting details
  return {"ok": True, "n": n, "label": label, "wall_time": row[0], "at": float(row[1])}
VIDEO_SERVICE = "qNarrowRoadEncodeData"   # the road camera's low-res preview, already H.264
FRAME_HZ = 10.0


# ---------------------------------------------------------------- replay (any computer)

def load_schema():
  import capnp
  schema = HERE.parent / "schema"
  capnp.remove_import_hook()
  return capnp.load(str(schema / "log.capnp"), imports=[str(schema)])


def find_logs(inputs):
  """rlog preferred over qlog, sorted by segment number."""
  files = []
  for p in map(Path, inputs):
    if p.is_dir():
      files += [f for f in p.rglob("*") if f.is_file() and ("rlog" in f.name or "qlog" in f.name)]
    elif p.is_file():
      files.append(p)

  def seg(f):
    for part in (f.parent.name, f.name):
      for b in reversed(part.split("--")):
        if b.isdigit():
          return (str(f.parent.parent), int(b))
    return (str(f), 0)
  by_seg = {}
  for f in sorted(files, key=seg):
    k = seg(f)
    if k not in by_seg or "rlog" in f.name:
      by_seg[k] = f
  return [by_seg[k] for k in sorted(by_seg)]


class Replay:
  """Plays log files into a State at real time (or faster), with pause/seek controls."""
  live = False

  def __init__(self, files, speed=1.0, start=0.0, car=None):
    self.log = load_schema()
    self.files = files
    self.car = (car, True) if car else None     # which car: said on the command line, or found in the drive
    self.car_fixed = car is not None
    self.speed = speed
    self.paused = False
    self.lock = threading.Lock()
    self.state = State()
    self.seg_t0 = {}        # segment index -> first event time relative to route start
    self.route_t0 = None
    self.pending_seek = start if start > 0 else None
    self.route = files[0].parent.parent.name if files else "?"
    self.duration_s = None
    self.reanchor = False   # set when speed changes, so the clock restarts from "now"
    self.cache = {}         # segment index -> events, filled one segment ahead in the background
    self.cache_lock = threading.Lock()
    self.video = video.VideoFeed()
    self.loading = False
    self.has_video = any((f.parent / "qcamera.ts").exists() for f in files)

  def get(self, i):
    """Events for segment i, and start loading segment i+1 so playback doesn't stall at the boundary."""
    with self.cache_lock:
      evs = self.cache.pop(i, None)
      self.cache.clear()
    if evs is None:
      evs = self.read(i)
    if i + 1 < len(self.files):
      def load(j=i + 1):
        e = self.read(j)
        with self.cache_lock:
          self.cache[j] = e
      threading.Thread(target=load, daemon=True).start()
    return evs

  def read(self, i):
    data = self.files[i].read_bytes()
    if self.files[i].suffix == ".bz2":
      data = bz2.decompress(data)
    elif data[:4] == b"\x28\xb5\x2f\xfd":
      import zstandard
      with zstandard.ZstdDecompressor().stream_reader(data) as r:
        data = r.read()
    try:
      evs = list(self.log.Event.read_multiple_bytes(data))
    except Exception as e:  # truncated last segment
      print(f"segment {i}: {e}", file=sys.stderr)
      evs = []
    want = set(SERVICES) | CAM_EVENTS
    evs = [e for e in evs if e.which() in want]
    evs.sort(key=lambda e: e.logMonoTime)
    # openpilot says which car it is once in every segment, but not at its start: look ahead for it
    cp = next((e.carParams for e in evs if e.which() == "carParams"), None)
    if cp is not None:
      self.car = (self.car[0] if self.car_fixed else cp.carFingerprint, cp.openpilotLongitudinalControl)
    return [e for e in evs if e.which() != "carParams"]

  def rel(self, ev):
    return ev.logMonoTime * 1e-9 - self.route_t0

  def control(self, q):
    cmd = q.get("cmd", [""])[0]
    with self.lock:
      if cmd == "pause":
        self.paused = True
      elif cmd == "play":
        self.paused = False
      elif cmd == "speed":
        self.speed = max(0.25, min(16.0, float(q.get("x", ["1"])[0])))
        self.reanchor = True
      elif cmd == "seek":
        self.pending_seek = max(0.0, float(q.get("t", ["0"])[0]))
      elif cmd == "jump":
        self.pending_seek = max(0.0, self.state.t - (self.state.t0 or 0) + float(q.get("dt", ["0"])[0]))
      elif cmd == "next_down":
        self.pending_seek = ("next_down", self.state.t - (self.state.t0 or 0))
      else:
        return False
    return True

  def run(self):
    while True:
      self._play_from(self._resolve_seek())
      if self.pending_seek is None:      # reached the end: loop
        self.pending_seek = 0.0

  def _resolve_seek(self):
    with self.lock:
      target, self.pending_seek = self.pending_seek, None
    if isinstance(target, tuple):        # find the next downshift after time `now`, show it from 15 s before
      now = target[1]
      found = self._scan_next_down(now)
      target = max(0.0, found - 15.0) if found is not None else now
    return target or 0.0

  def _scan_next_down(self, after):
    st = State(car=self.car)
    st.t0 = self.state.t0
    start_seg = self._seg_for(after)
    for i in range(start_seg, len(self.files)):
      evs = self.read(i)
      if self.car and st.car_id != self.car:
        st.set_car(*self.car)
      for ev in evs:
        if self.route_t0 is None:
          self.route_t0 = ev.logMonoTime * 1e-9
        n = len(st.shifts)
        st.ingest(ev)
        if len(st.shifts) > n:
          if st.shifts[-1][1] < 0 and self.rel(ev) > after + 1:
            return self.rel(ev)
          st.shifts.clear()
    return None

  def _seg_for(self, target):
    best = 0
    for i, t in sorted(self.seg_t0.items()):
      if t <= target:
        best = i
    return best

  def _video_frames(self, i):
    """Preview-camera frames for segment i (empty if qcamera.ts wasn't pulled or nobody is watching)."""
    f = self.files[i].parent / "qcamera.ts"
    if not self.video.viewers or not f.exists():
      return None
    try:
      return video.ts_frames(f.read_bytes())
    except Exception as e:
      print(f"segment {i} video: {e}", file=sys.stderr)
      return None

  def _play_from(self, target):
    """Fast-forward (no sleeping) to `target` seconds, then play in real time until a seek or the end."""
    with self.lock:
      self.state = State(car=self.car)
    self.loading = target > 0   # catching up to the target: pages are told to wait instead of being shown the race
    self.video.reset()
    i0 = self._seg_for(target)
    wall0 = sim0 = None
    for i in range(i0, len(self.files)):
      evs = self.get(i)
      if not evs:
        continue
      if self.car and self.state.car_id != self.car:
        with self.lock:
          self.state.set_car(*self.car)
      if self.route_t0 is None:
        self.route_t0 = evs[0].logMonoTime * 1e-9
      self.seg_t0.setdefault(i, self.rel(evs[0]))
      vframes, vnext = None, None
      for ev in evs:
        t = self.rel(ev)
        if t >= target:
          # camera: hand out the frames that belong to this moment (20 per second within the segment)
          if vframes is None and self.video.viewers:
            vframes = self._video_frames(i) or []
          if vframes:
            want = min(len(vframes), int((t - self.seg_t0[i]) * video.FPS) + 1)
            if vnext is None:
              vnext = want - 1
            while vnext < want:
              self.video.push(vframes[vnext][0], vframes[vnext][1])
              vnext += 1
          if wall0 is None:
            wall0, sim0 = time.monotonic(), t
            self.loading = False
          # pace: sim time advances at `speed` x wall time; pausing freezes it
          while True:
            if self.pending_seek is not None:
              return
            if self.paused:
              time.sleep(0.05)
              wall0, sim0 = time.monotonic(), t
              continue
            if self.reanchor:
              self.reanchor = False
              wall0, sim0 = time.monotonic(), t
            ahead = (t - sim0) / self.speed - (time.monotonic() - wall0)
            if ahead < -0.3:   # fell behind (slow segment load): carry on from here, don't sprint to catch up
              wall0, sim0 = time.monotonic(), t
            if ahead <= 0:
              break
            time.sleep(min(ahead, 0.05))
            if self.paused or self.pending_seek is not None:
              continue
        with self.lock:
          if self.state.t0 is None:
            self.state.t0 = self.route_t0
          self.state.ingest(ev)
      if i == len(self.files) - 1:
        self.duration_s = self.state.t - self.route_t0

  def info(self):
    return {"source": "replay", "route": self.route, "speed": self.speed, "paused": self.paused,
            "segments": len(self.files), "duration_s": self.duration_s, "video": self.has_video, "loading": self.loading,
            "errors": dict(self.state.errors), "car": self.state.car.PAGE}


# ---------------------------------------------------------------- live (on the comma)

class Live:
  """Subscribes to openpilot's messages on the comma. Subscribe only: never publishes."""
  live = True

  def __init__(self, can_every=3, car=None):
    try:
      from openpilot.cereal import messaging
    except ImportError:
      from cereal import messaging
    self.messaging = messaging
    self.lock = threading.Lock()
    self.car_fixed = car is not None
    self.saved = None
    try:
      self.saved = (car, True) if car else tuple(json.loads(CAR.read_text()))
      self.state = State(car=self.saved)
    except (OSError, ValueError, TypeError):
      self.state = State()      # first time on this comma: the plain page until openpilot says which car it is
    self.can_every = can_every  # decode 1 in N raw-CAN packets: gear/RPM change slowly, saves CPU
    self.socks = {s: messaging.sub_sock(s, conflate=False) for s in BASE_SERVICES}
    self._car()
    self.route = "live"
    self.video = video.VideoFeed()
    self.video_sock = None   # subscribed only while a page has the camera panel open
    self.cam_socks = None    # the road model and camera aim, for the overlays: same rule
    self.watching = False

  def _car(self):
    """Once the car is known, subscribe to what its file reads. Once each, and kept (see _video for why)."""
    st = self.state
    if st.car_id is None:
      return
    if self.car_fixed and st.car_id[0] != self.saved[0]:
      with self.lock:
        st.set_car(self.saved[0], st.car_id[1])
    for s in st.car.SERVICES:
      if s not in self.socks:
        self.socks[s] = self.messaging.sub_sock(s, conflate=False)
    if st.car_id != self.saved and not self.car_fixed and st.car_id[0] not in ("", "MOCK"):
      self.saved = st.car_id
      try:
        CAR.write_text(json.dumps(st.car_id))
      except OSError as e:
        print(f"could not save which car this is: {e}", file=sys.stderr, flush=True)

  def control(self, q):
    return False  # nothing to control live: the page is view-only

  def run(self):
    while True:   # a surprise in one pass must not end the dashboard's data
      try:
        self._run()
      except Exception as e:  # noqa: BLE001
        print(f"live loop error: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
        time.sleep(1)

  def _run(self):
    n = 0
    while True:
      for name, sock in self.socks.items():
        evs = self.messaging.drain_sock(sock)
        if name == "can":
          n += 1
          if n % self.can_every:   # drained but not decoded this round
            continue
        with self.lock:
          for ev in evs:
            self.state.ingest(ev)
      self._car()
      self._video()
      time.sleep(0.05)

  def _video(self):
    """Forward the comma's own low-res H.264 preview frames, untouched, and feed the overlay. Subscribe only.

    The sockets are made once, on first use, and kept for the life of the process. openpilot's message queues have a
    fixed number of reader slots and never hand one back, so opening and closing readers each time someone opens the
    Cameras tab could in time push openpilot's own readers off for a moment. While nobody watches we just don't read.
    """
    if not self.video.viewers:
      if self.watching:
        self.watching = False
        self.video.reset()   # drop old frames now, while nobody is watching
      return
    if self.video_sock is None:
      self.video_sock = self.messaging.sub_sock(VIDEO_SERVICE, conflate=False)
      self.cam_socks = [self.messaging.sub_sock(s, conflate=True) for s in CAM_SERVICES]   # newest message only
    if not self.watching:      # viewing starts again: throw away what piled up meanwhile
      self.watching = True
      self.messaging.drain_sock_raw(self.video_sock)
    for sock in self.cam_socks:
      ev = self.messaging.recv_one_or_none(sock)
      if ev is not None:
        with self.lock:
          self.state.ingest(ev)
    for ev in self.messaging.drain_sock(self.video_sock):
      ed = getattr(ev, VIDEO_SERVICE)
      self.video.push(bytes(ed.data), bool(ed.idx.flags & 8), bytes(ed.header), ed.width, ed.height)

  def info(self):
    return {"source": "live", "route": "live", "video": True, "errors": dict(self.state.errors), "car": self.state.car.PAGE}


# ---------------------------------------------------------------- web server

class Hub:
  """Builds one frame every 1/FRAME_HZ seconds and hands it to every open page."""

  def __init__(self, src):
    self.src = src
    self.cond = threading.Condition()
    self.frame = None
    self.seq = 0
    self.last_t = None

  def run(self):
    while True:
      if getattr(self.src, "loading", False):   # replay is fast-forwarding to where it should start
        time.sleep(0.05)
        continue
      with self.src.lock:
        st = self.src.state
        f = st.frame() if st.t0 is not None else None
      if f is not None:
        if f["t"] == self.last_t:      # paused or loading: nothing new to send
          time.sleep(0.02)
          continue
        if st.history and "radar" in st.history[-1]:
          st.history[-1] = {k: v for k, v in st.history[-1].items() if k != "radar"}   # radar objects are not kept in the history
        st.history.append(f)
        self.last_t = f["t"]
        with self.cond:
          self.frame = f
          self.seq += 1
          self.cond.notify_all()
      time.sleep(max(0.02, 1 / (FRAME_HZ * getattr(self.src, "speed", 1.0))))


def make_handler(src, hub):
  class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
      pass

    def send(self, code, body, ctype="application/json"):
      b = body if isinstance(body, bytes) else body.encode()
      self.send_response(code)
      self.send_header("Content-Type", ctype)
      self.send_header("Content-Length", str(len(b)))
      self.send_header("Cache-Control", "no-store")
      self.end_headers()
      self.wfile.write(b)

    def do_GET(self):
      u = urlparse(self.path)
      if u.path in ("/", "/index.html"):
        return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
      if u.path in ("/phone", "/phone.html"):
        return self.send(200, PHONE.read_bytes(), "text/html; charset=utf-8")
      if u.path == "/info":
        return self.send(200, json.dumps(src.info()))
      if u.path == "/van":
        with src.lock:
          d = src.state.van.report(src.state.v)
        return self.send(200, json.dumps(d))
      if u.path == "/control":
        q = parse_qs(u.query)
        if q.get("cmd", [""])[0] == "reset_g":     # the G-force tab's "most" marks: the dashboard's own numbers only
          src.state.van.reset_gmax()
          return self.send(200, json.dumps({"ok": True, **src.info()}))
        ok = src.control(q)
        return self.send(200 if ok else 403, json.dumps({"ok": ok, **src.info()}))
      if u.path == "/overlay":
        with src.lock:
          d = src.state.cam.report()
        return self.send(200, json.dumps(d))
      if u.path == "/events":
        return self.events()
      if u.path == "/video":
        return self.video()
      self.send(404, "not found", "text/plain")

    def do_POST(self):
      u = urlparse(self.path)
      if u.path == "/bookmark":
        q = parse_qs(u.query)
        label, at = q.get("label", [""])[0], None
        if label in MARK_DETAILS:
          try:
            at = float(q.get("at", [""])[0])       # which mark this describes
          except ValueError:
            return self.send(400, json.dumps({"ok": False, "error": "a detail needs the mark it describes"}))
        elif label not in MARK_LABELS:
          return self.send(400, json.dumps({"ok": False, "error": "unknown label"}))
        try:
          return self.send(200, json.dumps(save_mark(src, label, at)))
        except OSError as e:
          return self.send(500, json.dumps({"ok": False, "error": str(e)}))
      self.send(404, "not found", "text/plain")

    def video(self):
      """Fragmented MP4 stream of the preview camera. 204 if no frames arrive (car off, or no qcamera.ts)."""
      started, idle = False, 0
      try:
        for chunk in src.video.stream():
          if isinstance(chunk, str):     # codec string arrives just before the first bytes
            self.send_response(200)
            self.send_header("Content-Type", "video/mp4")
            self.send_header("X-Codec", chunk)
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            started = True
          elif chunk:
            self.wfile.write(chunk)
            self.wfile.flush()
            idle = 0
          else:
            idle += 1
            if not started and idle >= 3:
              return self.send(204, b"")
            if started and idle >= 5:
              return
      except OSError:      # the page was closed, or the device left the Wi-Fi
        pass

    def events(self):
      self.send_response(200)
      self.send_header("Content-Type", "text/event-stream")
      self.send_header("Cache-Control", "no-store")
      self.end_headers()
      try:
        self.wfile.write(f"event: info\ndata: {json.dumps(src.info())}\n\n".encode())     # first: it says how to draw this car
        with src.lock:
          hist = list(src.state.history)
        self.wfile.write(f"event: history\ndata: {json.dumps(hist)}\n\n".encode())
        seq = hub.seq
        last_info = 0.0
        while True:
          with hub.cond:
            hub.cond.wait_for(lambda: hub.seq != seq, timeout=1)
            seq, f = hub.seq, hub.frame
          msg = f"data: {json.dumps(f)}\n\n" if f else ": keepalive\n\n"
          if time.monotonic() - last_info > 1:
            msg += f"event: info\ndata: {json.dumps(src.info())}\n\n"
            last_info = time.monotonic()
          self.wfile.write(msg.encode())
          self.wfile.flush()
      except OSError:      # the page was closed, or the device left the Wi-Fi
        pass
  return H


def main():
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  sub = ap.add_subparsers(dest="mode", required=True)
  r = sub.add_parser("replay", help="play recorded logs")
  r.add_argument("paths", nargs="*", default=[str(SAMPLE)], help="drive folder(s) or rlog/qlog files. Left out: the sample drive")
  r.add_argument("--speed", type=float, default=1.0)
  r.add_argument("--start", type=float, default=0.0, help="seconds into the route")
  lv = sub.add_parser("live", help="run on the comma")
  lv.add_argument("--can-every", type=int, default=3)
  for p in (r, lv):
    p.add_argument("--car", help="use this car's file instead of asking openpilot, for example HONDA_ODYSSEY")
    p.add_argument("--port", type=int, default=8099)
    p.add_argument("--host", default="0.0.0.0")
  a = ap.parse_args()

  try:
    os.nice(19)  # lowest CPU priority: openpilot always comes first
  except OSError:
    pass

  if a.mode == "replay":
    files = find_logs(a.paths)
    if not files:
      raise SystemExit("no rlog/qlog files found")
    print(f"{len(files)} segments, first {files[0]}")
    src = Replay(files, a.speed, a.start, a.car)
  else:
    src = Live(a.can_every, a.car)
  hub = Hub(src)
  threading.Thread(target=src.run, daemon=True).start()
  threading.Thread(target=hub.run, daemon=True).start()
  srv = ThreadingHTTPServer((a.host, a.port), make_handler(src, hub))
  srv.daemon_threads = True
  print(f"dashboard on http://localhost:{a.port}  ({a.mode})")
  srv.serve_forever()


if __name__ == "__main__":
  main()
