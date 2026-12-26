#!/usr/bin/env python3
"""Look for things that should not be made public. Run it before every push.

  python tools/privacy_check.py                 every file git would publish in this repo
  python tools/privacy_check.py --words my.txt  also look for your own words, one a line (your name, street, plate ...)

Keep the words file out of the repo. This catches the usual slips. It does not replace reading what you publish.
"""
import argparse
import re
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = {
  "VIN": re.compile(r"\b(?=[A-HJ-NPR-Z0-9]*\d)(?=[A-HJ-NPR-Z0-9]*[A-Z])[A-HJ-NPR-Z0-9]{11}\d{6}\b"),
  "comma ID": re.compile(r"\b(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{16}\b"),
  "email address": re.compile(r"\b[\w.+-]+@(?!users\.noreply\.github\.com|anthropic\.com)[\w-]+\.[a-z]{2,}\b"),
  "home folder": re.compile(r"(?:/Users/|/home/)(?!you\b|comma\b)\w+"),
  "home network address": re.compile(r"\b(?:192\.168\.(?!43\.1\b)\d+\.\d+|10\.\d+\.\d+\.\d+)\b"),
  "GPS position": re.compile(r"(?<![\d.])-?\d{1,3}\.\d{5,}\s*,\s*-?\d{1,3}\.\d{5,}"),
  "key or token": re.compile(r"BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_\w{20,}|eyJ\w{20,}\.\w+"),
  "private link": re.compile(r"claude\.ai/(?:code|artifact|chat|project)|connect\.comma\.ai/[0-9a-f]{16}"),
}
SKIP = {"licenses", "schema"}
SELF = {"tools/privacy_check.py", "tests/test_dashboard.py"}


def text_problems(name, text, words):
  for n, line in enumerate(text.splitlines(), 1):
    for what, pat in TEXT.items():
      m = pat.search(line)
      if m:
        yield f"{name}:{n}: {what}: {m.group(0)}"
    for w in words:
      if re.search(r"(?<!\w)" + re.escape(w) + r"(?!\w)", line, re.I):
        yield f"{name}:{n}: your word: {w}"


def png_problems(name, data):
  """Pictures can carry text and location of their own."""
  p = 8
  while p + 8 <= len(data):
    size, kind = struct.unpack(">I4s", data[p:p + 8])
    if kind in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
      yield f"{name}: the picture carries hidden notes ({kind.decode()})"
    p += size + 12


def drive_problems(path, name):
  """A shared drive may hold only what make_sample.py lets through, with the made-up GPS and odometer."""
  sys.path.insert(0, str(ROOT / "tools"))
  from make_sample import CAN_KEEP, KEEP, LAT0, LON0, ODO, SEND_KEEP, START_MILES, events
  from server import load_schema
  ok = set(KEEP) | {"can", "sendcan", "gpsLocationExternal", "radarTracks"}
  seen = set()
  log = load_schema()
  for ev in events([path], log):
    w = ev.which()
    bad = set()
    if w not in ok:
      bad.add(f"holds {w}")
    elif w == "carParams":
      # only the car's model may be in here: anything else, and it is no longer the same bytes as one with just that
      m = log.Event.new_message()
      m.logMonoTime, m.valid = ev.logMonoTime, ev.valid
      c = m.init("carParams")
      c.carFingerprint, c.openpilotLongitudinalControl = ev.carParams.carFingerprint, ev.carParams.openpilotLongitudinalControl
      if m.to_dict() != ev.to_dict():
        bad.add("holds carParams with more than the car's model")
    elif w == "gpsLocationExternal":
      g = ev.gpsLocationExternal
      if abs(g.latitude - LAT0) > 1 or abs(g.longitude - LON0) > 1:
        bad.add("holds a real GPS position")
      elif g.unixTimestampMillis:
        bad.add("holds the date")
    elif w == "can":
      for c in ev.can:
        d = bytes(c.dat)
        if c.address == ODO and c.src == 0:
          if not -1 <= ((d[0] << 16) | (d[1] << 8) | d[2]) / 1.609344 - START_MILES < 500:
            bad.add("holds a real odometer reading")
        elif c.address not in CAN_KEEP.get(c.src, ()):
          bad.add(f"holds car message {hex(c.address)}, which is not on the list")
    elif w == "sendcan" and any(c.address not in SEND_KEEP for c in ev.sendcan):
      bad.add("holds a sent message that is not on the list")
    for x in sorted(bad - seen):
      yield f"{name}: {x}"
    seen |= bad


def check(words=()):
  names = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
  out = []
  for name in filter(None, names):
    p = ROOT / name
    if not p.is_file() or Path(name).parts[0] in SKIP:
      continue
    if p.suffix == ".png":
      out += png_problems(name, p.read_bytes())
    elif p.name == "rlog.zst":
      out += drive_problems(p, name)
    elif p.suffix in (".ts", ".hevc", ".zst", ".bz2", ".jpg", ".jpeg", ".mp4", ".mov"):
      out.append(f"{name}: look at this by eye. This check cannot read it.")
    elif name not in SELF:
      out += text_problems(name, p.read_text(encoding="utf-8", errors="replace"), words)
  return out


def main():
  ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
  ap.add_argument("--words", help="a text file with your own words to look for, one a line")
  a = ap.parse_args()
  words = [w.strip() for w in Path(a.words).read_text().splitlines() if w.strip()] if a.words else []
  found = check(words)
  print("\n".join(found) if found else "Nothing found.")
  sys.exit(1 if found else 0)


if __name__ == "__main__":
  main()
