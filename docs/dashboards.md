# The dashboards

Two pages come from the same program: one for an iPad or any large screen, one for an iPhone. These pictures are from the [sample drives](replay.md#the-sample-drives), paused. The location and odometer in them are made up.

Colors mean the same thing everywhere: **light grey** is you, **green** is openpilot, **cyan** is Honda's own cruise control, **blue** is what the van did, **purple** is the car ahead, **pink** is a downshift.

## iPad page

### The top bar, on every tab

- **Who is driving** in one large word: MANUAL, HONDA ACC or OPENPILOT. The line below says what it is doing, such as "following car ahead", or the distance setting while Honda's own cruise drives.
- **The gauge:** speed, set speed (MAX), gear, and engine rpm as the blue arc. The ring glows green or cyan when a system drives. It turns dashed while you override with the gas.
- **Pedals:** brake on the left, gas on the right. Each has a bar for YOU and one for AUTO.
- **Car ahead:** distance, gap in seconds, and how fast you are closing.
- The odometer, and openpilot's own alerts when there are any.

With the van off, the page says **Waiting for the van**. If the device can't reach the comma, it says **Can't reach the comma** and reconnects by itself. The iPhone page does the same. Van, Trip and Comma keep their last numbers on screen and say so at the top.

### Drive

![Drive tab](images/ipad-drive.png)

The last 60 seconds, from cause to effect: gas and brake, gear, engine rpm, acceleration, speed. Read straight down at one moment to see the gas go on, the downshift, and the push. The strip along the top of each chart shows who was driving.

"Computer asks" is what openpilot wants. "Van actual" is what it got. The dashed line on the rpm chart is the speed going into the transmission, and the gap between the two lines is the torque converter slipping.

Tap a chart to hold them all and read exact values.

### Following

![Following tab](images/ipad-following.png)

Everything the van's front radar sees, from above, out to 400 feet. The car being followed is purple, cars going your way are blue circles, oncoming traffic is an orange diamond, and grey squares are standing still, mostly signs and poles.

The dashed green line is about where openpilot wants the car ahead to be. It is our own copy of openpilot's formula, so it is approximate. Below are distance, closing speed, and asked versus actual acceleration, then the raw commands for troubleshooting.

### G-force

![G-force tab](images/ipad-gforce.png)

A ball that moves the way you feel pushed. The dotted outline joins the most seen in each direction this trip. Sideways comes from the van's own sensor, so a tilted road shows as a small steady push.

### Steering

![Steering tab](images/ipad-steering.png)

The steering wheel at its real angle, who is steering, and the speed of each wheel. In a turn the outside wheels go faster, and the bars show it.

### Van

![Van tab](images/ipad-van.png)

The van from above: tire pressures and how much they changed this trip, doors, front seat belts, lights and turn signals. Below it are switches and warnings, including whether lane keeping is on, the gear picked with the shift paddles, and the message on the van's own dash (with a question mark if we haven't seen that one ourselves). Then come coolant, engine load, intake air, battery, fuel level, outside air and oil life.

Fuel level follows a scan tool's fuel percent. The two were compared on three drives, from 10% to 95%, and agreed to about a point. Turning and speeding up move the fuel around in the tank, so the page shows the middle reading of the last five minutes. Five minutes is this dashboard's choice, not a standard: on one drive it narrowed the swing from 13 points to 2. It starts over whenever the van has been off, so it is right again a few seconds after a fill-up.

Outside air reads high when parked with a warm engine. The van reports belts for the front seats only.

### Trip

![Trip tab](images/ipad-trip.png)

Distance, time, who drove and for how long, approximate fuel use, and the route so far as a line. There is no street map, since that would need internet and would tell a map company where you are. The route in this picture is made up.

### Cameras

![Cameras tab with the overlays on black](images/ipad-cameras.png)

The comma's own small road preview, with what openpilot sees drawn on top: its path, the lane lines, the car it is following, and radar dots. Tap a button to turn one on or off, and tap the picture to fill the screen.

The picture here has no video on purpose, because real video shows other people's cars. In the car the road appears behind the lines. Video is only read while this tab is open.

### Comma

![Comma tab](images/ipad-comma.png)

How hard the comma is working: processor, memory, fan, and its temperature over the whole trip.

## iPhone page

Meant for a glance: big numbers, no charts, no scrolling. Built for an iPhone in portrait.

| Speeds | Trip |
|---|---|
| ![Speeds view](images/phone-speeds.png) | ![Trip view](images/phone-trip.png) |

**Speeds**

- The same gauge, with who is driving. When openpilot drives, a label says what is holding the speed: SET SPEED, FOLLOWING, or MODEL, which means openpilot's reading of the road.
- **MAX** is the speed you set. **PLAN** is where openpilot is heading over the next 2.5 seconds. **PCM_SPEED** is the speed it asks the van's cruise control for.
- **CAR AHEAD** is its speed and distance. **PCM_GAS** is the most gas openpilot allows the van, out of 198.
- **STEERING** shows who is turning the wheel: you, openpilot, or openpilot with your hands helping ("+ you"). The small wheel turns with the real one.
- **ONCOMING** is the speed of the nearest car coming the other way, from the radar. It appears when there is one and clears 3 seconds after the last. The radar only sees them on roads without much between the directions.
- The compass letters come from GPS, so they hold their last value when stopped.

**Trip** shows time, miles and who drove, for this drive and for all drives since the last long stop.

**MARK and GOOD** save the moment to a file on the comma (`bookmarks.csv`), so you can find it in the recording later. MARK is for something to look at later, GOOD for when it drove well. MARK stays lit for eight seconds, and in that time you can add a word such as SURGE or BRAKE. These are the dashboard's own notes. They don't protect a drive from being deleted the way a bookmark on the comma does.
