# How it looks, and why

The look follows the [Astro UX Design System](https://www.astrouxds.com) dark theme by Rocket Communications. Astro was made for people who watch live systems for hours, which is close to what this is. The color values are copied into each page, so a page stays one file that works with no internet. Astro's web components are not used.

## One color per meaning

These hold on every tab, on both pages.

| Color | Means |
|---|---|
| Light grey | You: your gas, your brake, your set speed |
| Green | openpilot: what it asks for and does |
| Cyan | The car's own adaptive cruise |
| Blue | What the car actually did: speed, rpm, gear, acceleration |
| Purple | The car ahead |
| Pink | A downshift |
| Amber, red | A warning or something critical, always with a shape or words too |

Dashed lines are plans and targets. Solid lines are things that happened.

Green and cyan are status colors in Astro. Here they say who is driving, which is one place this strays from it.

## Rules

- **Nothing jumps.** Text that comes and goes has a space reserved for it.
- **Never color alone.** A warning also has a shape or a word.
- **Blank beats wrong.** When a value is missing the page shows a dash, never a zero.
- **A dash beats a wrong number.** Every main number has a believable range in `dashboard/limits.py`, such as 0 to 9,000 for rpm. Anything outside it shows as a dash.
- **Say when it's rough.** Fuel, mpg and openpilot's target distance are labeled approximate on the page.
- **Cause before effect.** The Drive charts run top to bottom: pedals, gear, rpm, acceleration, speed. Read straight down at one moment and you see the gas go on, the downshift, the rpm jump and the push.
- **Two different jobs.** The iPad page is for studying a drive. The iPhone page is for a glance: big numbers, no charts, no scrolling.
- **No sound and no flashing.**
- **Same page live and in replay.** Replay adds a banner on top and a control bar at the bottom, so a recording can't be mistaken for the real thing.
- **Portrait first.** Landscape works too.

## Things we tried and dropped

- Three separate lights for manual, Honda and openpilot. Only one is ever on, so one big word is clearer.
- The gas limit on the gas chart. It sat flat at its maximum and squashed the line you want to see.
- Showing speed under the set speed as a number. Both numbers are already on the page.
- A last-minute speed chart on the phone. It invited study at the wrong time.
