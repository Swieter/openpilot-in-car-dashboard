# openpilot in-car dashboard

A live dashboard for a car running [openpilot](https://github.com/commaai/openpilot). It runs on the comma in the car and shows on an iPad or iPhone over the comma's own Wi-Fi. The same pages can also replay a recorded drive on any computer.

I built it for my 2018 Honda Odyssey. **The Honda part only fits that van and its close relatives.** Much of the rest should work on other cars openpilot supports, but nobody has tried. See [other vehicles](docs/other-vehicles.md).

![The Drive tab while openpilot is driving](docs/images/ipad-drive.png)

## Why I made it, and why I'm sharing it

My van kept surging on the highway when openpilot followed another car. I wanted to see what openpilot was asking for and what the van actually did, while it was happening. I also geek out on collecting and analyzing analytics and telemetry.

It also helps show some of the inner workings of the car, and it ties real-world physics to graphs. You feel a turn or a push of the gas, and you see it on the screen at the same moment. Kids find this way cool.

I'm sharing it so others can use it or adapt it to their own car.

I like to "build awesome things, with great people, have fun and make money." More at [www.swieter.net](https://www.swieter.net).

## It stays in the car

- No cloud, no account and no internet. The comma serves the page, and the iPad or phone joins the comma directly.
- It only listens. It never sends anything to openpilot or the car.
- Replay runs on your own computer and uploads nothing.

This is not [comma connect](https://connect.comma.ai), which is comma's service for looking at drives on the web after they upload. This shows what is happening now, in the car, including things openpilot doesn't put on its own screen: the gear, engine rpm, how hard each pedal is pressed and by whom, every object the radar sees, tire pressures and more.

## Try it in two minutes

You don't need a comma or a car. Three short sample drives are included: highway, city and a pair of turns.

```
git clone https://github.com/Swieter/openpilot-in-car-dashboard.git
cd openpilot-in-car-dashboard
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python dashboard/server.py replay
```

Open <http://localhost:8099> for the iPad page and <http://localhost:8099/phone> for the phone page.

## The three parts

**1. The dashboards.** Two web pages. The iPad page has eight tabs for a passenger who wants to study a drive. The iPhone page is a few big numbers. [Every view, with pictures](docs/dashboards.md)

| iPad: car ahead | iPad: the van | iPhone |
|---|---|---|
| ![Radar view of the cars ahead](docs/images/ipad-following.png) | ![The van from above with tires, doors and switches](docs/images/ipad-van.png) | ![Big speed gauge and four numbers](docs/images/phone-speeds.png) |

**2. The program on the comma.** A small Python program that reads openpilot's messages and serves the pages. It sits in its own folder and changes nothing in openpilot. [Install, undo and what it costs](docs/on-the-comma.md)

**3. Replay.** Plays a recorded drive through the same pages, with pause, skip and "next downshift". [How to use it](docs/replay.md)

```
  the car ──► openpilot ──► dashboard program ──► comma's Wi-Fi ──► iPad or iPhone
                 on the comma, listening only

  recorded drive ──► the same program ──► a browser on your computer
```

## Does it slow openpilot down?

Not that we could measure. Over 11 recorded drives, about 14 hours in all, it averaged 7 to 8% of one of the comma's eight processor cores, or about 1% of the whole processor. It used 50 to 80 MB of memory, around 2%. openpilot dropped no camera or driving model frames on any of them.

We also did a load test: an iPad and an iPhone running at the same time for about 20 minutes of a drive, with the iPad on the Cameras tab showing the live camera feed with every overlay on. The dashboard used about 14% of one core and 73 MB of memory. openpilot dropped no camera frames, and the comma peaked at 72 °C with no heat warning. That is one drive with two devices, so treat it as a good sign rather than a limit.

[The measurements](docs/on-the-comma.md#what-it-costs-the-comma)

## Connect an iPad or iPhone to the comma

These are the menu names on a comma four with openpilot 1.0.

1. On the comma, open Settings, then **network**.
2. Tap **tethering password** and set your own. Every comma ships with the same published password, and the dashboard has none of its own.
3. Turn on **enable tethering**.
4. On the iPad or iPhone, join the Wi-Fi network that starts with `weedle-`.
5. Open `http://192.168.43.1:8099`, or `http://192.168.43.1:8099/phone` for the phone page. Type the `http://`.

The comma leaves its usual Wi-Fi while tethering is on. For a full-screen page, use Share, then Add to Home Screen.

**Anyone on that network can see the page, including where the car is and the camera.** Keep the password to people you trust.

## Before you use it

- The screen is for a passenger. Mount it where the driver isn't tempted to watch it.
- This is a hobby project tested on one 2018 Honda Odyssey with a comma four and openpilot 1.0. An openpilot update can break it. The page tells you when it can't read something, and [a script](docs/on-the-comma.md#when-openpilot-updates) checks a new version ahead of time.
- Some readings are rough, mainly fuel and mpg. The page says which.

## Using an AI to set this up

[AGENTS.md](AGENTS.md) tells an AI assistant how this works, what it must never do, and how to install, change or adapt it. Point yours at that file first.

## More

- [How it looks, and why](docs/design.md)
- [Using this on another car, or adding yours](docs/other-vehicles.md)
- [2018 Honda Odyssey CAN map](https://github.com/Swieter/honda-odyssey-2018-can), the list of car signals behind the Honda numbers

## Ideas

Things that would be fun or useful to try. None of these are planned or promised. Pick one up if you like it, or open an issue with your own.

- **More cars.** A file for each new car, starting with other Hondas. [Here's how to add yours](docs/other-vehicles.md).
- **Try the plain page in another car.** It has only been tested with drives from this van.
- **Asked and actual.** One gauge that shows what openpilot asked for next to what the car did.
- **Which lane you're in.** Work it out from the lane lines and road edges openpilot sees, such as "lane 2 of 3".
- **Road type and lines.** Highway or two-lane, solid or dashed. openpilot doesn't report either, so it would need a map or its own look at the camera.
- **Who is steering, on the phone.** You, openpilot, or openpilot with your hands helping. The iPad page has this on its Steering tab.
- **Oncoming speed, on the phone.** The nearest car coming the other way, from the radar. The iPad page shows them on its Following tab.
- **A better compass on the phone.** More than two letters, such as a dial or the heading in degrees.
- **A simpler phone page.** PCM_GAS and PCM_SPEED were there to track down a surging problem. Without them there is room for something else, or for bigger numbers.
- **Better trip tracking.** Split a drive into segments, for example between stops, and show them clearly.
- **Signal detective.** Parked, for kids: open a door or press a button and see which signal changes.
- **Drive summary.** Downshifts, smoothness and the moments you marked, after each trip.
- **Two drives side by side.** Replay a before and an after together.
- **Newer openpilot versions.** Check that everything still works when comma puts out a release.

## Credits and license

Made by [Swieter](https://github.com/Swieter) and [Claude](https://claude.com), Anthropic's AI. Swieter owns the van, decided what it should show and tested it on the road. Claude wrote most of the code and the docs.

MIT, see [LICENSE](LICENSE). The look follows the [Astro UX Design System](https://www.astrouxds.com) by Rocket Communications. The log format and many signal definitions come from comma.ai's openpilot and opendbc. [THIRD_PARTY.md](THIRD_PARTY.md) has the details and their licenses.

Not connected to comma.ai, Honda or Rocket Communications.
