#!/usr/bin/env python3
"""What the dashboard cost the comma during a drive, read from the drive's own logs (openpilot records every process).

  python tools/comma_cost.py logs/<drive> [more drives]

Prints one line per 5 minutes and one per drive: processor use in percent of ONE core, memory in MB, the comma's
hottest reading, and camera frames the driving model dropped. "Share" is the fairer
memory number: openpilot's message memory is used by many programs at once, and this splits it between them.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dashboard"))
sys.path.insert(0, str(ROOT / "tools"))
from make_sample import events  # noqa: E402
from server import find_logs, load_schema  # noqa: E402

NAME = "dashboard/server.py"


def main():
  if len(sys.argv) < 2:
    sys.exit(__doc__)
  log = load_schema()
  for p in sys.argv[1:]:
    last, use, mem, own, hot, drop, first, all_cpu, cores = {}, [], [], [], [], [], None, [], 0
    print(f"# {Path(p).name.split('_')[-1]}")   # some tools put the comma's ID in front of an underscore
    for ev in events(find_logs([p]), log):
      w = ev.which()
      t = ev.logMonoTime * 1e-9
      first = t if first is None else first
      if w == "procLog":
        for pr in ev.procLog.procs:
          if any(NAME in a for a in pr.cmdline):
            cpu = pr.cpuUser + pr.cpuSystem
            if pr.pid in last and t > last[pr.pid][0]:
              use.append((t - first, 100 * (cpu - last[pr.pid][1]) / (t - last[pr.pid][0])))
            last[pr.pid] = (t, cpu)
            mem.append((t - first, pr.memRss / 1e6))
            if pr.memPss:
              own.append((t - first, pr.memPss / 1e6))
      elif w == "deviceState":
        hot.append((t - first, ev.deviceState.maxTempC))
        c = list(ev.deviceState.cpuUsagePercent)
        if c:
          cores = len(c)
          all_cpu.append(sum(c) / len(c))
      elif w == "modelV2":
        drop.append(ev.modelV2.frameDropPerc)
    if not use:
      print("  the dashboard was not running")
      continue
    end = use[-1][0]
    for a in range(0, int(end) + 1, 300):
      cut = lambda xs: [x for s, x in xs if a <= s < a + 300]   # noqa: B023, E731
      u, m, o, h = cut(use), cut(mem), cut(own), cut(hot)
      if u and m and h:
        print(f"  {a // 60:4d} min   {sum(u) / len(u):5.1f}% of a core   {max(m):5.1f} MB ({max(o) if o else float('nan'):.1f} share)   {max(h):4.0f} C")
    u = [x for _, x in use]
    # the 10 s peak: single samples are 2 s apart and jump about
    p10 = max(sum(u[i:i + 5]) / len(u[i:i + 5]) for i in range(max(1, len(u) - 4)))
    print(f"  drive: {end / 60:.0f} min, average {sum(u) / len(u):.1f}% of one of {cores} cores, highest 10 s {p10:.1f}%, memory {mem[0][1]:.0f} to {mem[-1][1]:.0f} MB "
          f"(most {max(x for _, x in mem):.0f}), its share {own[0][1] if own else float('nan'):.0f} to {own[-1][1] if own else float('nan'):.0f} MB, hottest {max(x for _, x in hot):.0f} C, comma as a whole {sum(all_cpu) / len(all_cpu):.0f}% busy, "
          f"most frames dropped {max(drop) if drop else float('nan'):.1f}%")


if __name__ == "__main__":
  main()
