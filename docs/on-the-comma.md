# On the comma

The dashboard is a small Python program in its own folder, `/data/dashboard`. It uses the Python that openpilot already has, so nothing else is installed.

It has run on a comma four with openpilot 1.0 in a 2018 Honda Odyssey. Other combinations are untested.

## How it works

openpilot's parts talk to each other through messages: the car's state, the plan, the radar, the raw car data. The dashboard subscribes to those, like openpilot's own screen does. Ten times a second it sends one small record to each open page.

It is built to stay out of the way:

- **It only listens.** It never publishes a message, never sends anything to the car and never changes an openpilot setting. A test in this repo checks for that.
- **It runs at the lowest priority.** When openpilot and the dashboard both want the processor, openpilot goes first.
- **A failure stays inside it.** If it crashes, the page stops and openpilot carries on.
- Camera messages are read only while someone has the Cameras tab open.

The only files it writes are its own log, your bookmarks, and which car it was last in.

## Which car it is in

openpilot says which car it is connected to each time the car is turned on. The dashboard picks that car's file, or the plain page if there isn't one, and remembers it for next time. Until the first drive after an install, it says "car" and shows only the basics. [More on other cars](other-vehicles.md)

## Install

1. On the comma, open Settings, then **developer**. Turn on SSH and enter your GitHub username, so the comma accepts your key.
2. Find its address under Settings, then **network**. Your computer must be on the same Wi-Fi.
3. With the car off, from this repo's folder on your computer:

```
device/install.sh <comma-ip>                # runs until the next restart
device/install.sh <comma-ip> --autostart    # also starts whenever the comma does
```

4. Open `http://<comma-ip>:8099`. With the car off you will see the page waiting for data.

Start without `--autostart`, take a drive, and add it once you're happy. To update, pull the latest version and run the same command. The old files are kept in a dated folder next to the new ones.

With `--autostart`, one line is added to `/data/continue.sh`, the comma's boot script. It waits 20 seconds and starts the dashboard. openpilot updates leave that file alone, but reinstalling openpilot or resetting the comma does not, so you would need to install again.

**What was tested.** Installing over an older version, undoing it, and installing again with `--autostart` all worked on one comma four with openpilot 1.0, with the car off. A first install on a comma that never had the dashboard was only tried on a stand-in. Read the scripts before you run them. They are short.

Two things to know if you install often:

- Each install keeps the old version in its own `backup-` folder. Nothing deletes them, so clear out old ones now and then.
- Restart the comma after several installs in a row. openpilot has a fixed number of places for programs that listen, and each start of the dashboard uses one until the next restart.

## Undo

```
device/uninstall.sh <comma-ip>          # stop it and take out the boot line
device/uninstall.sh <comma-ip> --all    # also delete the folder and your bookmarks
```

If the comma can't be reached over SSH, a reset from its own settings removes everything too, along with your drives and settings.

## Connect without home Wi-Fi

In the car, the iPad or phone joins the comma directly. The steps are in the [README](../README.md#connect-an-ipad-or-iphone-to-the-comma). The address is always `http://192.168.43.1:8099`.

The iPad may have no internet while it is on the comma's network. The dashboard doesn't need any.

## What it costs the comma

Very little. These numbers come from openpilot's own logs of 11 drives in December 2026, about 14 hours, on a comma four.

| | Dashboard | For comparison |
|---|---|---|
| Processor, average | 7 to 8% of one core | The comma has 8 cores, so about 1% of the total |
| Processor, busiest 10 seconds | 13% of one core | The whole comma was 31 to 41% busy on average |
| Memory | 48 to 81 MB | About 2% of the 3.6 GB on board |
| Dropped camera frames | None | |
| Dropped driving model frames | None | |
| Hottest processor reading | 67 to 76 °C by drive | |

- **The memory number is on the high side.** It includes openpilot's shared message memory, which many programs use at once. Split fairly, the dashboard's part was about 31 to 46 MB.
- **Memory stayed flat for hours.** It ended two drives of more than four hours within 2 MB of where it began. On one later drive it stepped from 48 to 80 MB in the first 15 minutes and then held there through the next day. We don't know why. More open pages is one guess.
- **Load test: iPad and iPhone together, with the camera feed.** On one later drive both ran at the same time for about 20 minutes. The iPad was on the Cameras tab with every line and the radar dots on, and the iPhone was on its own page. The dashboard used 14% of one core, up from 8% just before the Cameras tab was opened, and 73 MB of memory, up from 48 MB. The Cameras tab costs more because it also passes the small video through. No camera frames were dropped, the driving model kept its usual speed, and the comma peaked at 72 °C with no heat warning. The dashboard doesn't record which devices are connected, so that part comes from our notes on the drive.
- **Not measured:** how much each extra iPad or phone adds. We also have no matched drives with and without the dashboard, so we can't say what it does to temperature.
- **Slightly older version.** The 11 drives came just before a few small fixes to how rpm and g-force are read. We don't expect those to change the cost.

You can measure your own. openpilot records the use of every program in each drive's log:

```
tools/copy_drives.sh <comma-ip> <drive>
python tools/comma_cost.py logs/<drive>
```

## When openpilot updates

The comma updates openpilot by itself, and an update can rename or drop something the dashboard reads. When that happens only those readings go blank, and the page says so at the top. Details are at `/info`.

You can check a version before the comma takes it:

```
git clone --depth 1 -b release-mici --recurse-submodules https://github.com/commaai/openpilot.git /tmp/openpilot
python dashboard/check_release.py /tmp/openpilot
```

`FAIL` means something was removed. `WARN` means it still exists but nothing seems to fill it in.

## If something is wrong

| What you see | Try |
|---|---|
| Page doesn't open | Is the device on the comma's Wi-Fi? Did you type `http://`? |
| Page opens, numbers are blank | The car is off, or it's a car without [its own file](other-vehicles.md) |
| "can't read ..." at the top | openpilot changed. Look at `/info` and run the check above. |
| No camera picture | The camera runs only while the car is on |
| Phone screen turns itself off | Set Auto-Lock to Never. A page can't keep an iPhone awake from a plain `http` address. |
| Anything else | Read `/data/dashboard/dashboard.log` on the comma |
