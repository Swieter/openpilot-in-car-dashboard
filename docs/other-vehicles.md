# Using this on another car, and adding gauges

Everything about a car sits in one file in `dashboard/vehicles/`. openpilot says which car it is connected to, and the dashboard picks the file that matches.

| File | For |
|---|---|
| `honda_odyssey_2018.py` | The van this was built for. openpilot uses one name for the 2018 to 2020 US Odyssey, so all three get this file. Only a 2018 was checked. |
| `generic.py` | Every other car openpilot supports. It reads only what openpilot reports in the same way for all of them. |

**The plain page has never been in another car.** We tried it on two of the Odyssey's own drives by ignoring the Honda file. Who was driving matched every time, nearly all radar objects matched (96% and 99%), the P, R and D lever followed the real gear, and sideways g was usually within 0.03 g of the van's own sensor. If you try it on yours, please open an issue and say how it went.

## What you get without a file for your car

| What you see | On any car |
|---|---|
| Speed, set speed, who is driving, alerts, the car ahead, openpilot's plan | Yes |
| Steering wheel, camera view and overlays, route line, compass, the comma's load and temperature | Yes |
| Radar objects | If openpilot reads your car's radar. If not, the page draws just the car ahead that the camera sees. |
| G-force | Yes. Sideways is worked out from the comma's motion sensor and the speed. |
| Gear | The lever only: P, R, N, D |
| Pedals | On or off for your foot. AUTO shows how much openpilot asks for, not what the car does. |
| Doors, driver's belt, parking brake, blind spot warnings, fuel | If openpilot reports them for your car. Many cars leave some out. |
| Engine rpm, gear number, commands sent to the car, wheel speeds, tires, lights, mpg | No. Those need your car's own signals, so the page leaves them out. |

On some cars openpilot only steers, and the car's own cruise control does the gas and brake. The page says so, and leaves out openpilot's plan for speed.

## Add your car

1. **Record a drive** and copy it with `tools/copy_drives.sh`. Play it in replay. You should see the plain page.
2. **Find openpilot's name for your car.** It is `carParams.carFingerprint` in the drive, and the names are listed in each brand's `values.py` in [opendbc](https://github.com/commaai/opendbc) (`opendbc/car`).
3. **Copy `honda_odyssey_2018.py`** to a new file named for your car. Put its name in `FINGERPRINTS`, and add the class to `CARS` in `dashboard/vehicles/__init__.py`.
4. **Fill in the signals.** opendbc's DBC files (`opendbc/dbc`) name the messages and where each value sits. The top of `generic.py` lists every name the pages look for and its unit. Leave out what you can't find.
5. **Set `PAGE`:** what to call the car and its cruise control, the number of gears, top rpm, what full gas and full brake read, and which gauges and switches to show. Anything not listed is hidden.
6. **Prove each one.** Compare speed with GPS, open one door at a time, let a little air out of one tire. The opendbc name is a good clue, not proof. Several were wrong on this van.
7. **Run the tests** (`python -m unittest discover tests`). They check that the file is complete.

If only a few signals are known, start the class from `Generic` and call `super().read(...)` first. You keep everything on the plain page and add to it.

## Add a gauge or a switch

Say your car reports oil pressure in byte 3 of message `0x123` on bus 0. All of it goes in the car's file:

1. **Read it.** Add `0x123` to the messages the file reads (on the Odyssey that is `ADDRS`, which also feeds `CAN_IDS`). Then, where the file handles car messages (`_can` and `_switches` on the Odyssey), turn it into a value with a name you choose:

   ```python
   elif a == 0x123 and len(d) >= 4:
     x["oil_psi"] = d[3] * 0.5
   ```

2. **Show it.** Add a line under a heading in `PAGE["gauges"]`: name, label, unit, low end, high end, usual from, usual to, decimals.

   ```python
   ["oil_psi", "Oil pressure", " psi", 0, 100, 20, 80, 0],
   ```

3. **Look at it in replay** with a drive where you know what it should read. Use a raw drive of your own. The sample drives hold only the messages the dashboard already reads.
4. **Prove it** against something else: the car's display, a scan tool, or a change you made on purpose. Until then put "(unproven)" in the label.

A switch or warning light works the same way: set `sw["my_switch"]` to 1 or 0 and add `["my_switch", "My switch", 0]` to `PAGE["switches"]`. The last number is 1 for a warning, which turns it amber.

These appear on the Van tab (called Car on other cars). A value for the top bar, a chart or the phone page takes more: add it to `frame()` in `dashboard/state.py`, then draw it in `index.html` or `phone.html`. Follow the [design rules](design.md), and hide it with a word in `PAGE["has"]` so cars without it stay clean.

Give a new value a believable range in `dashboard/limits.py`, so an empty or garbled message shows a dash. `python tools/check_values.py <folder>` prints the lowest and highest of each value in your drives.

Messages the car sends on its own are all this can read. Values a scan tool has to ask for don't appear, because the dashboard never sends anything.

## More about car files

The [Odyssey CAN map](https://github.com/Swieter/honda-odyssey-2018-can) shows what a finished map looks like and how each signal was tested.

The van picture with doors and tires is drawn for a minivan. For another shape, leave `picture` out of `PAGE["has"]` or draw your own in `index.html`.

To try a file before openpilot names the car, or to see the plain page with the sample drives:

```
python dashboard/server.py replay --car HONDA_ODYSSEY logs/<drive>
python dashboard/server.py replay --car none
```

A pull request with your car's file, and how you checked each signal, is welcome.
