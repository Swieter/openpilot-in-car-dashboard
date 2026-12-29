# Instructions for AI agents

This is a dashboard for a car running openpilot on a comma. Part of it runs on the comma, next to software that steers and brakes a real car. Read this before you change, install or explain anything.

## Rules

1. **Listen only.** The dashboard reads openpilot's messages. Never add code that publishes a message, sends anything to the car, or writes an openpilot setting. `tests/test_dashboard.py` checks for this. Don't weaken that test.
2. **Never edit openpilot itself** to make the dashboard work.
3. **Replay first.** Try every change against a recorded drive on a computer before it goes near a comma.
4. **Ask before touching a comma.** Installing, restarting or removing needs the owner's yes each time, and the car must be off. Say what will change and how to undo it.
5. **Keep each message reader open.** openpilot's message queues have a fixed number of reader slots and don't give them back. Subscribe once and hold on to it. Never subscribe again per page view.
6. **Keep it light.** The program runs at the lowest priority (`nice 19`). If you add a message or a loop, measure the cost with `tools/comma_cost.py` on a drive made afterward.
7. **No personal data in the repo.** A raw drive holds the VIN, GPS track, odometer and comma ID. Only drives made by `tools/make_sample.py` may be committed. Run `tools/privacy_check.py` before every push. Check screenshots by eye for the odometer, a map trace and license plates.
8. **Don't guess car signals.** The Honda numbers in `dashboard/vehicles/honda_odyssey_2018.py` were checked on one 2018 Odyssey. The same message can mean something else on another car, even another Honda. Mark anything you haven't checked as unproven, in the code and on the page.
9. **The screen is for a passenger.** Don't add anything that asks the driver to read or tap while moving.

## Where things are

| Path | What it does |
|---|---|
| `dashboard/server.py` | Replay source, live source and the web server |
| `dashboard/state.py` | Turns openpilot messages into one small record (a "frame") ten times a second |
| `dashboard/vehicles/` | One file per car: which messages to read, what they mean, the scales, and what the pages show. `generic.py` covers every car that has no file, and its first lines list the names a car file fills in |
| `dashboard/van.py` | Trip totals, GPS and the comma's own health |
| `dashboard/overlay.py` | openpilot's road model and camera aim, for drawing over the video |
| `dashboard/video.py` | Repackages the comma's small camera preview for a browser |
| `dashboard/index.html`, `phone.html` | The iPad and iPhone pages. One file each, no build step, no outside requests |
| `dashboard/limits.py` | The believable range of each number. Outside it, the page shows a dash. `tools/check_values.py` compares the ranges with real drives |
| `dashboard/check_release.py` | Checks a new openpilot version against what the dashboard reads |
| `device/` | Install, start, stop and uninstall on the comma |
| `tools/` | Copy drives, scrub a drive for sharing, measure cost, check privacy |
| `schema/` | openpilot 1.0's log format, used by replay |
| `sample/` | Three short scrubbed drives |

## Commands

```
python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
python dashboard/server.py replay              # then open http://localhost:8099 and /phone
python -m unittest discover tests
python tools/privacy_check.py
```

`/info` lists messages the dashboard could not read. It should say `"errors": {}`.

Web addresses the server answers: `/`, `/phone`, `/events` (the live feed), `/info`, `/van`, `/overlay`, `/video`, `/control` (replay controls, and resetting the highest g numbers), `POST /bookmark`.

## Common jobs

**Installing it for someone.** Read [docs/on-the-comma.md](docs/on-the-comma.md). Ask which car it is. Only a 2018 US Odyssey was tried. Any other car without its own file gets the plain page, so say what that leaves out ([docs/other-vehicles.md](docs/other-vehicles.md)) before going further. Show them the replay first.

**openpilot was updated.** Run `dashboard/check_release.py` against the new version. Fix `FAIL` lines in `state.py`, `van.py`, `overlay.py` or `vehicles/generic.py`, and update `READS` in the same change.

**Changing a page.** Follow [docs/design.md](docs/design.md): one color per meaning, nothing jumps around, status is never color alone. Check portrait and landscape.

**Adding a car.** Follow [docs/other-vehicles.md](docs/other-vehicles.md#add-your-car).

- Ask the owner for a recorded drive first. Without one you can't check anything.
- Take the car's name from `carParams.carFingerprint` in that drive. Don't guess it.
- Start from opendbc's file for that car. Leave out any signal you can't find, and never borrow one from the Odyssey.
- Everything about the car goes in its own file. If a page or `state.py` seems to need a line about one car, add a setting to `PAGE` instead.
- Play the drive and tell the owner which values you checked, against what, and which are still guesses. Offer a short list of simple tests, parked where possible, to prove the rest.
- Check that the Odyssey samples still play the same.

**Adding a gauge or switch.** Follow [docs/other-vehicles.md](docs/other-vehicles.md#add-a-gauge-or-a-switch). On the Van tab it needs only the car's file: read the value, then list it in `PAGE`. Mark it "(unproven)" in its label until it has been compared with something real. If the value has to be requested from the car, as a scan tool does, it can't be added: that would break rule 1.

**A bug that shows only in the car.** Live, the messages are read one service after another, so they arrive slightly out of time order. Replay reads them in order and will not show such a bug. Shuffle the order in a test.

## Style

Python: two-space indent, standard library plus pycapnp and zstandard only, since it has to run on the comma's own Python. Write docs in plain words, and say what was checked and what wasn't.
