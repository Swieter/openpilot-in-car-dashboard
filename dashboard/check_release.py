#!/usr/bin/env python3
"""Check a new openpilot release against the dashboard BEFORE (or right after) the comma updates.

Usage:   python dashboard/check_release.py /path/to/openpilot-checkout

Runs on any computer with pycapnp. It only reads files; it never talks to the comma.
It answers two questions for every value the dashboard reads from openpilot:

  1. Does the value still exist in the release's message definitions?  (missing = the reading goes blank)
  2. Does any openpilot code still fill it in?                          (unset   = the reading is silently wrong)

It also feeds an empty message of each kind through the dashboard's own code, to catch anything
this list forgot. The values decoded from the van's own CAN messages (gear, rpm, gas, PCM
commands) do not depend on openpilot's version and are not checked here.

Keep READS in step with state.py and server.py.
"""
import os
import re
import sys

# service -> fields the dashboard reads (see state.py and server.py)
READS = {
  "carState": ["vEgo", "aEgo", "vCruise", "gasPressed", "brakePressed", "cruiseState.enabled", "doorOpen", "seatbeltUnlatched", "leftBlinker", "rightBlinker", "steeringAngleDeg", "steeringPressed"],
  "deviceState": ["maxTempC", "freeSpacePercent", "thermalStatus", "cpuUsagePercent", "memoryUsagePercent", "fanSpeedPercentDesired"],
  "peripheralState": ["voltage", "fanSpeedRpm"],
  "modelV2": ["position", "laneLines", "laneLineProbs"],        # roadEdges too, but only compiled code sets it
  "extrinsicsCalibration": ["rpyCalib", "calStatus", "height"],
  # also read, set by compiled code so not checkable here: narrowRoadCameraState.sensor, gpsLocationExternal altitude and bearingDeg
  "gpsLocationExternal": ["latitude", "longitude", "speed"],
  "carControl": ["enabled", "longActive", "actuators.accel"],
  "longitudinalPlan": ["aTarget", "longitudinalPlanSource"],
  "radarState": ["leadOne.present", "leadOne.dRel", "leadOne.vRel", "leadOne.vLead"],
  "selfdriveState": ["alertText1", "alertText2", "alertStatus", "personality"],
  "qNarrowRoadEncodeData": ["data", "header", "width", "height", "idx.flags"],
  "can": [],
  "sendcan": [],
}


def find(root, *candidates):
  for c in candidates:
    p = os.path.join(root, c)
    if os.path.exists(p):
      return p
  return None


def field_exists(schema, path):
  """Walk a dotted path through capnp struct schemas."""
  for part in path.split("."):
    fields = schema.fields
    if part not in fields:
      return False
    try:
      schema = fields[part].schema
    except Exception:  # noqa: BLE001  (leaf value, nothing below it)
      schema = None
  return True


def writers(code_dirs, leaf):
  """Python files that appear to assign this field. A heuristic: good at spotting 'nobody sets this any more'."""
  x = re.escape(leaf)
  # .leaf = ...   |   .a, x.leaf = ...   |   "leaf": ...   |   leaf=... (keyword)
  # or .init("leaf", n) for a list
  pat = re.compile(r"init\([\"']%s[\"']|\.%s\b(?:\s*,\s*[\w.\[\]]+)*\s*=(?!=)|[\"']%s[\"']\s*:|\b%s\s*=(?!=)" % (x, x, x, x))
  hits = []
  for d in code_dirs:
    for dirpath, _, files in os.walk(d):
      if "test" in dirpath:
        continue
      for fn in files:
        if fn.endswith(".py"):
          try:
            if pat.search(open(os.path.join(dirpath, fn), encoding="utf-8", errors="ignore").read()):
              hits.append(os.path.join(dirpath, fn))
          except OSError:
            pass
  return hits


def main():
  if len(sys.argv) != 2:
    sys.exit(__doc__)
  root = sys.argv[1]
  cereal = find(root, "openpilot/cereal", "cereal")
  car_dir = find(root, "opendbc_repo/opendbc/car", "opendbc/car", "openpilot/cereal", "cereal")
  if not cereal or not os.path.exists(os.path.join(cereal, "log.capnp")):
    sys.exit(f"no cereal/log.capnp under {root}")
  code_dirs = [p for p in (find(root, "openpilot/selfdrive", "selfdrive"), find(root, "openpilot/system", "system"),
                            car_dir if "opendbc" in car_dir else None) if p]

  import capnp
  capnp.remove_import_hook()
  log = capnp.load(os.path.join(cereal, "log.capnp"), imports=[cereal, car_dir])
  event_fields = log.Event.schema.fields

  problems, warnings = [], []
  for service, paths in READS.items():
    if service not in event_fields:
      problems.append(f"{service}: message no longer exists")
      continue
    schema = event_fields[service].schema
    for path in paths:
      if not field_exists(schema, path):
        problems.append(f"{service}.{path}: REMOVED from the message definitions")
      elif service != "qNarrowRoadEncodeData" and code_dirs and not writers(code_dirs, path.split(".")[-1]):
        warnings.append(f"{service}.{path}: still defined, but no code found that sets it (reading may be meaningless)")

  # run the dashboard's own code on an empty message of each kind
  sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
  from state import SERVICES, State
  st = State()
  for s in SERVICES:
    m = log.Event.new_message()
    m.logMonoTime = 10**9
    m.init(s, 1) if s in ("can", "sendcan") else m.init(s)
    st.ingest(m.as_reader())
  st.frame()
  for s, err in st.errors.items():
    problems.append(f"{s}: dashboard code fails on it: {err}")

  n = sum(len(v) for v in READS.values())
  print(f"checked {n} values in {len(READS)} messages against {root}")
  for w in warnings:
    print("WARN  " + w)
  for p in problems:
    print("FAIL  " + p)
  if not problems and not warnings:
    print("OK    everything the dashboard reads is still there and still set")
  sys.exit(1 if problems else 0)


if __name__ == "__main__":
  main()
