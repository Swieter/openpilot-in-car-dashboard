#!/usr/bin/env python3
"""Prints the lowest and highest of every number the pages show, over your own drives, and how often one was outside its
range in dashboard/limits.py (those show as a dash). Reads the logs only. No position is printed.

  python tools/check_values.py <folder with rlog files> [more folders]
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "dashboard"))
import limits  # noqa: E402
from make_sample import events  # noqa: E402
from server import find_logs, load_schema  # noqa: E402
from state import State  # noqa: E402

seen, out = {}, {}      # name -> [lowest, highest, how many]   name -> [how many outside, examples]
real = limits.sane


def watch(key, x):
  y = real(key, x)
  if key in limits.LIMITS and isinstance(x, (int, float)) and not isinstance(x, bool):
    if y is None:
      o = out.setdefault(key, [0, []])
      o[0] += 1
      if len(o[1]) < 5 and x not in o[1]:
        o[1].append(x)
    else:
      s = seen.setdefault(key, [x, x, 0])
      s[0], s[1], s[2] = min(s[0], x), max(s[1], x), s[2] + 1
  return y


limits.sane = watch
schema = load_schema()
for folder in sys.argv[1:]:
  st, k = State(), 0.0
  n = 0
  for ev in events(find_logs([folder]), schema):
    st.ingest(ev)
    if not 0 <= st.t - k < 0.1:          # ten times a second, as the pages get it
      k, n = st.t, n + 1
      st.frame()
      if n % 10 == 0:
        st.van.report(st.v)
  print(folder, "read problems:", st.errors or "none")
print(f"\n{'value':<16}{'lowest':>10}{'highest':>10}{'allowed':>20}{'readings':>11}{'outside':>9}")
for key, (lo, hi) in limits.LIMITS.items():
  s, o = seen.get(key), out.get(key, [0, []])
  print(f"{key:<16}{s[0] if s else '-':>10}{s[1] if s else '-':>10}{f'{lo} to {hi}':>20}{s[2] if s else 0:>11}{o[0]:>9}  {o[1] or ''}")
