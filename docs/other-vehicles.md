# Using this on another car

This was built for a US 2018 Honda Odyssey and has only been tried on that one van. openpilot treats the 2018 to 2020 US Odyssey as one car, so 2019 and 2020 are probably close.

Many of the numbers come from openpilot's own messages, which look the same on every car it supports. The rest are read straight from Honda messages and mean nothing on another car. They will be blank or, worse, wrong.

| What you see | Comes from | On another car |
|---|---|---|
| Speed, set speed, who is driving, alerts, steering angle, car ahead, openpilot's plan | openpilot | Should work |
| Camera view and overlays, GPS trail, compass, the comma's load and temperature | openpilot | Should work |
| Doors and driver's belt, in simple form | openpilot (`carState.doorOpen`, `seatbeltUnlatched`) | Read already, but the van picture uses Honda's detail |
| Wheel speeds, radar objects, park and reverse | Honda messages | openpilot has a common version for many cars (`carState.wheelSpeeds`, `radarTracks`, `carState.gearShifter`). The code doesn't use it yet. |
| Gear number, engine rpm, gas, brake amounts, commands sent to the car | Honda messages | Needs that car's signals |
| Tires, lights, fuel, oil life, switches, sideways g | Honda messages | Needs that car's signals |

## Mapping a car by hand today

1. Record a drive and copy it with `tools/copy_drives.sh`. Play it. Everything from openpilot should already move.
2. Find your car's file in [opendbc](https://github.com/commaai/opendbc) (`opendbc/dbc`). It names the messages and where each value sits.
3. Replace the entries in `CAN`, `STOCK` and `SENT` in `dashboard/honda_can.py`. Keep the names on the left (`rpm`, `gear`, `car_gas` and so on), since the pages look for those. Delete what you can't find, so it goes blank.
4. Do the same for `_can` and `_switches` in `dashboard/van.py`, and set `TANK_GAL`.
5. Change the scales in `index.html` and `phone.html`: top rpm (`RPM_MAX`), nine gears, full gas at 128, full brake at 150.
6. Prove each one. Compare speed with GPS, open one door at a time, let a little air out of one tire. The opendbc name is a good clue, not proof. Several were wrong on this van.

The [Odyssey CAN map](https://github.com/Swieter/honda-odyssey-2018-can) shows what a finished map looks like and how each signal was tested.

## The plan: one file per car

The next version moves everything about the car into one file, so nobody has to edit the rest.

```
vehicles/
  generic.py               only openpilot's common messages, for any supported car
  honda_odyssey_2018.py    this van
```

Each file would hold:

1. **Words:** the car's name, and what to call its own cruise control.
2. **Signals:** which messages to read, and how to turn each into a standard name and unit, such as `engine_rpm` or `tire_front_left_psi`.
3. **Scales:** number of gears, top rpm, full gas, full brake, tank size.
4. **What it has:** which tabs and gauges it can fill. The page hides the rest.

openpilot already says which car it is connected to (`carParams.carFingerprint`), so the right file can be picked by itself, with `generic` as the fallback.

If you get another car working before then, a pull request with your signals and how you checked them would help.
