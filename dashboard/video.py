"""Listen-only camera preview for the dashboard.

The comma already encodes a small H.264 preview of the road camera for its logs (the "qcamera":
about 526x330, 20 frames a second, 256 kbit/s). This module takes those already-encoded frames and
repackages them, byte for byte, into fragmented MP4 that a browser's <video> tag can play through
Media Source Extensions. No decoding or re-encoding happens here, so it costs very little CPU.

  live:   frames come from the `qNarrowRoadEncodeData` message (subscribe only)
  replay: frames come from `qcamera.ts` files next to the rlogs, if they were pulled

Pure Python, standard library only. Nothing here sends anything to openpilot.
"""
import struct
import threading
from collections import deque

FPS = 20
TIMESCALE = 20000
FRAME_DUR = TIMESCALE // FPS


# ---------------------------------------------------------------- H.264 helpers

def split_annexb(data):
  """Split an Annex B byte stream (00 00 01 start codes) into NAL units."""
  nals, i, n = [], 0, len(data)
  start = None
  while True:
    j = data.find(b"\x00\x00\x01", i)
    if j < 0:
      break
    if start is not None:
      end = j - 1 if j > 0 and data[j - 1] == 0 else j
      nals.append(data[start:end])
    start = j + 3
    i = start
  if start is not None and start < n:
    nals.append(data[start:])
  return [x for x in nals if x]


class _Bits:
  def __init__(self, b):
    self.b, self.p = b, 0

  def u(self, n):
    v = 0
    for _ in range(n):
      v = (v << 1) | ((self.b[self.p >> 3] >> (7 - (self.p & 7))) & 1)
      self.p += 1
    return v

  def ue(self):
    z = 0
    while self.u(1) == 0:
      z += 1
    return (1 << z) - 1 + (self.u(z) if z else 0)

  def se(self):
    k = self.ue()
    return (k + 1) // 2 if k & 1 else -(k // 2)


def sps_size(sps):
  """(width, height) from an SPS NAL unit."""
  rbsp = bytearray()
  i = 1
  while i < len(sps):  # strip emulation-prevention bytes
    if i + 2 < len(sps) and sps[i] == 0 and sps[i + 1] == 0 and sps[i + 2] == 3:
      rbsp += b"\x00\x00"
      i += 3
    else:
      rbsp.append(sps[i])
      i += 1
  r = _Bits(bytes(rbsp) + b"\x00" * 8)
  profile = r.u(8)
  r.u(16)
  r.ue()
  chroma = 1
  if profile in (100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135):
    chroma = r.ue()
    if chroma == 3:
      r.u(1)
    r.ue(); r.ue(); r.u(1)
    if r.u(1):
      for k in range(8 if chroma != 3 else 12):
        if r.u(1):
          last = nxt = 8
          for _ in range(16 if k < 6 else 64):
            if nxt:
              nxt = (last + r.se()) % 256
            last = nxt or last
  r.ue()
  poc = r.ue()
  if poc == 0:
    r.ue()
  elif poc == 1:
    r.u(1); r.se(); r.se()
    for _ in range(r.ue()):
      r.se()
  r.ue(); r.u(1)
  w_mbs = r.ue() + 1
  h_units = r.ue() + 1
  frame_mbs_only = r.u(1)
  if not frame_mbs_only:
    r.u(1)
  r.u(1)
  cl = cr = ct = cb = 0
  if r.u(1):
    cl, cr, ct, cb = r.ue(), r.ue(), r.ue(), r.ue()
  sub_w = 1 if chroma in (0, 3) else 2
  sub_h = (1 if chroma in (0, 2, 3) else 2) * (2 - frame_mbs_only)
  return w_mbs * 16 - (cl + cr) * sub_w, h_units * 16 * (2 - frame_mbs_only) - (ct + cb) * sub_h


# ---------------------------------------------------------------- fragmented MP4 writer

def _box(kind, *parts):
  body = b"".join(parts)
  return struct.pack(">I4s", len(body) + 8, kind) + body


def _full(kind, version, flags, *parts):
  return _box(kind, struct.pack(">I", (version << 24) | flags), *parts)


MATRIX = struct.pack(">9I", 0x10000, 0, 0, 0, 0x10000, 0, 0, 0, 0x40000000)


def init_segment(sps, pps, width, height):
  avcc = _box(b"avcC", bytes([1, sps[1], sps[2], sps[3], 0xFF, 0xE1]), struct.pack(">H", len(sps)), sps,
              b"\x01", struct.pack(">H", len(pps)), pps)
  avc1 = _box(b"avc1", b"\x00" * 6, struct.pack(">H", 1), b"\x00" * 16, struct.pack(">HH", width, height),
              struct.pack(">II", 0x480000, 0x480000), b"\x00" * 4, struct.pack(">H", 1), b"\x00" * 32,
              struct.pack(">Hh", 0x18, -1), avcc)
  stbl = _box(b"stbl", _full(b"stsd", 0, 0, struct.pack(">I", 1), avc1), _full(b"stts", 0, 0, b"\x00" * 4),
              _full(b"stsc", 0, 0, b"\x00" * 4), _full(b"stsz", 0, 0, b"\x00" * 8), _full(b"stco", 0, 0, b"\x00" * 4))
  minf = _box(b"minf", _full(b"vmhd", 0, 1, b"\x00" * 8),
              _box(b"dinf", _full(b"dref", 0, 0, struct.pack(">I", 1), _full(b"url ", 0, 1))), stbl)
  mdia = _box(b"mdia", _full(b"mdhd", 0, 0, struct.pack(">IIIIHH", 0, 0, TIMESCALE, 0, 0x55C4, 0)),
              _full(b"hdlr", 0, 0, b"\x00" * 4, b"vide", b"\x00" * 12, b"dashboard\x00"), minf)
  tkhd = _full(b"tkhd", 0, 3, struct.pack(">IIIII", 0, 0, 1, 0, 0), b"\x00" * 8, struct.pack(">hhhH", 0, 0, 0, 0),
               MATRIX, struct.pack(">II", width << 16, height << 16))
  mvhd = _full(b"mvhd", 0, 0, struct.pack(">IIII", 0, 0, TIMESCALE, 0), struct.pack(">IH", 0x10000, 0x100),
               b"\x00" * 10, MATRIX, b"\x00" * 24, struct.pack(">I", 2))
  mvex = _box(b"mvex", _full(b"trex", 0, 0, struct.pack(">IIIII", 1, 1, FRAME_DUR, 0, 0x01010000)))
  ftyp = _box(b"ftyp", b"isom", struct.pack(">I", 0x200), b"isomiso5avc1mp41")
  return ftyp + _box(b"moov", mvhd, _box(b"trak", tkhd, mdia), mvex)


def fragment(seq, sample, key):
  """One frame as moof+mdat. `sample` is AVCC (4-byte length before each NAL)."""
  flags = 0x02000000 if key else 0x01010000
  trun_flags = 0x000001 | 0x000100 | 0x000200 | 0x000400
  tfhd = _full(b"tfhd", 0, 0x020000, struct.pack(">I", 1))
  tfdt = _full(b"tfdt", 1, 0, struct.pack(">Q", seq * FRAME_DUR))
  mfhd = _full(b"mfhd", 0, 0, struct.pack(">I", seq + 1))

  def moof(offset):
    trun = _full(b"trun", 0, trun_flags, struct.pack(">IiIII", 1, offset, FRAME_DUR, len(sample), flags))
    return _box(b"moof", mfhd, _box(b"traf", tfhd, tfdt, trun))
  size = len(moof(0))
  return moof(size + 8) + _box(b"mdat", sample)


class Muxer:
  """Per-viewer: turns Annex B frames into an init segment followed by one fragment per frame."""

  def __init__(self):
    self.seq = 0
    self.started = False

  def push(self, data, key, header=b"", width=0, height=0):
    """Returns bytes to send (possibly empty while waiting for the first keyframe)."""
    nals = split_annexb(data)
    out = b""
    if not self.started:
      if not key:
        return b""
      cfg = split_annexb(header) + nals
      sps = next((x for x in cfg if x[0] & 0x1F == 7), None)
      pps = next((x for x in cfg if x[0] & 0x1F == 8), None)
      if sps is None or pps is None:
        return b""
      if not (width and height):
        width, height = sps_size(sps)
      self.codec = "avc1.%02x%02x%02x" % (sps[1], sps[2], sps[3])
      out = init_segment(sps, pps, width, height)
      self.started = True
    sample = b"".join(struct.pack(">I", len(x)) + x for x in nals if x[0] & 0x1F not in (7, 8, 9))
    if not sample:
      return out
    out += fragment(self.seq, sample, key)
    self.seq += 1
    return out


# ---------------------------------------------------------------- feed shared by all viewers

class VideoFeed:
  """Latest frames from the camera, handed to every connected page. Holds about 3 seconds."""

  def __init__(self):
    self.cond = threading.Condition()
    self.frames = deque(maxlen=FPS * 3)   # (n, key, data, header, w, h)
    self.n = 0
    self.viewers = 0
    self.epoch = 0                        # bumps on a seek: viewers restart at the next keyframe

  def push(self, data, key, header=b"", width=0, height=0):
    with self.cond:
      self.n += 1
      self.frames.append((self.n, key, data, header, width, height))
      self.cond.notify_all()

  def reset(self):
    with self.cond:
      self.frames.clear()
      self.epoch += 1
      self.cond.notify_all()

  def stream(self):
    """Generator of byte chunks for one viewer: fragmented MP4, starting at a keyframe."""
    with self.cond:
      self.viewers += 1
    try:
      mux, last, epoch = Muxer(), 0, self.epoch
      while True:
        with self.cond:
          self.cond.wait_for(lambda: self.epoch != epoch or (self.frames and self.frames[-1][0] > last), timeout=2)
          if self.epoch != epoch:
            return   # page reconnects and starts clean after a seek
          batch = [f for f in self.frames if f[0] > last]
        if not batch:
          yield b""   # keepalive tick, lets the server notice a closed connection
          continue
        if last and batch[0][0] != last + 1:
          return     # fell behind and lost frames: restart clean
        out = b""
        for n, key, data, header, w, h in batch:
          was_started = mux.started
          out += mux.push(data, key, header, w, h)
          last = n
          if mux.started and not was_started:
            yield mux.codec   # a str, once, before the first bytes
        if out:
          yield out
    finally:
      with self.cond:
        self.viewers -= 1


# ---------------------------------------------------------------- replay source: qcamera.ts

def ts_frames(data):
  """Access units (Annex B bytes, is_key) from an MPEG-TS file holding one H.264 stream."""
  pid_v, cur, out = None, None, []

  def flush():
    if cur:
      au = bytes(cur)
      key = any(x and x[0] & 0x1F == 5 for x in split_annexb(au))
      out.append((au, key))
  for off in range(0, len(data) - 187, 188):
    if data[off] != 0x47:
      continue
    pusi = data[off + 1] & 0x40
    pid = ((data[off + 1] & 0x1F) << 8) | data[off + 2]
    afc = (data[off + 3] >> 4) & 3
    p = off + 4
    if afc & 2:
      p += 1 + data[p]
    if not afc & 1 or p >= off + 188:
      continue
    payload = data[p:off + 188]
    if pusi and payload[:3] == b"\x00\x00\x01" and 0xE0 <= payload[3] <= 0xEF:
      if pid_v is None:
        pid_v = pid
      if pid == pid_v:
        flush()
        cur = bytearray(payload[9 + payload[8]:])
        continue
    if pid == pid_v and cur is not None and not pusi:
      cur += payload
  flush()
  return out
