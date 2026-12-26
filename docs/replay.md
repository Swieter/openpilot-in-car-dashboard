# Replay

Replay plays a recorded drive through the same pages you see in the car, on any computer. Everything stays on that computer: nothing is uploaded and no account is needed.

![The replay controls along the bottom of the page](images/replay.png)

## The sample drives

```
python dashboard/server.py replay                  # highway
python dashboard/server.py replay sample/city      # town driving, then openpilot takes over
python dashboard/server.py replay sample/turns     # slower driving with turns
```

Open <http://localhost:8099> for the iPad page or <http://localhost:8099/phone> for the phone page. A phone or iPad on the same Wi-Fi can open `http://<your computer's address>:8099`.

| Drive | Length | What to look for |
|---|---|---|
| `sample/highway` | 1 min 50 s | openpilot drives the whole time, with MAX at 72. It follows a car, slows from 70 to about 52 mph at 1:00 and speeds up again, with downshifts at 0:46, 1:00 and 1:14. Good for Drive and Following. |
| `sample/city` | 2 min 10 s | A person drives through town: a wait behind a car, a left turn at 0:20, a stop at 1:00, another left at 1:15. openpilot takes over at 1:48 with MAX at 56. Good for Drive, Van and seeing who is driving change. |
| `sample/turns` | 1 minute | A person drives. Braking from 61 to 8 mph, then two sharp turns at 0:30 and 0:48. Good for G-force and Steering. |

In the highway and city drives openpilot was running with Swieter's own gas and speed tuning for this van, not the standard version, so PCM_GAS moves around. Standard openpilot 1.0 holds it at 198 on this van.

They are real drives with the private parts left out. The GPS track is made up (it wanders around the Atlantic) and so is the odometer. There is no video.

## Your own drives

The comma keeps its recent drives until it needs the space. With SSH turned on:

```
tools/copy_drives.sh <comma-ip>                    # everything still on the comma
tools/copy_drives.sh <comma-ip> 0000012a --video   # one drive, with camera files
python dashboard/server.py replay logs/<drive>
```

You can also download the `rlog` files from [comma connect](https://connect.comma.ai) and point replay at that folder. The small `qlog` files work but look choppy.

With `--video`, the Cameras tab shows the road.

## Controls

| Button | Does |
|---|---|
| Pause | Stops and starts |
| -30 s, +30 s, +5 min | Jumps |
| Next downshift | Finds the next one and starts 15 seconds before it |
| 1x, 2x, 4x | Speed |

On the command line, `--start 360` begins six minutes in and `--port` changes the port.

Tap any chart to hold every chart at that moment and read the values. Tap again to go on.

## Sharing a drive

**A raw drive gives away your VIN, where you live, where you went and what you passed.** Make a clean copy instead:

```
python tools/make_sample.py scan logs/<drive>      # what happens in each minute
python tools/make_sample.py make logs/<drive> --start 1200 --seconds 120 --out my-clip
```

It builds a new file from a short list of values the dashboard needs, makes up the GPS and odometer, and leaves everything else behind. Pick a stretch away from home, because speed and steering are real. Then run `python tools/privacy_check.py`.

## What replay doesn't show

A recording is read in perfect time order. In the car, messages arrive slightly out of order, so check anything about timing in the car too.
