# solar-kiosk

A full-screen solar and battery display for a Raspberry Pi and an HDMI screen. It reads an
**Enphase IQ Gateway** (local network), a **FranklinWH aGate** (local network over Modbus TCP, or the FranklinWH
cloud) and a
**WeatherFlow Tempest** weather station (local UDP broadcast), and combines them into one picture of
what the house is doing. With a Fusion Energy **SEM-Meter** in the breaker panel, it also shows what each
circuit is using, read from Home Assistant's MQTT broker.

Inspired by [FrankEnPoller](https://github.com/GasBandit/FrankEnPoller), a Windows tray app. A few of its rules
for combining the two systems are re-implemented here; no code is shared.

**Who it's for:** households with Enphase solar and a FranklinWH battery (a Tempest weather station is
optional) who want one clear, always-on picture of their energy on a computer or a small wall screen,
without being technical.

**What it isn't:** a control app (it never changes battery or inverter settings), a cloud service, or
something to expose to the internet. It runs on a Raspberry Pi on your home network.

**Status:** early. It runs, finds the devices, has a phone setup page, and shows the solar page in either of
two layouts, picked in Settings ([`docs/mockups/kiosk-layouts.html`](docs/mockups/kiosk-layouts.html)):

- **Rotating pages** (the default), one topic at a time: Now (a picture of the power flowing between solar,
  home, grid and battery, with backup time, self-powered and excess), Today (the day's charts, and totals for
  today, this week, this month and this year), Battery (its charge, how long it would last in an outage, and
  what it charged and gave the home today), Circuits (with a SEM-Meter: what each circuit is using now and
  used today, against the whole home), History (the last 7 days) and Panels (each solar panel). Tap a page to
  stay on it for a minute.
- **Tiles + chart**, everything on one screen: solar, home use, the grid (importing or exporting, and "Down" in
  an outage) and the battery, today's power and battery charts, backup time and today's excess. Nothing moves.
- The weather from the Tempest along the bottom of both.
- It fits a 10 to 16 inch touchscreen, a tablet or a computer, and on a phone it scrolls, with the pages as
  tabs. It's dark; add `?theme=light` to the address for light, or `?layout=tiles` (or `pages`) to try a
  layout on one screen without changing the setting.

Still to come: the solar check (how much the panels make for the sunlight the Tempest measures), which needs a
few weeks of readings to learn from, and alerts.

## Install on a Raspberry Pi

On a Raspberry Pi 4 or 5 running **Raspberry Pi OS (64-bit)**, Lite or Desktop, open a terminal and run:

```sh
curl -fsSL https://github.com/preston-peterson/solar-kiosk/releases/latest/download/install.sh | bash
```

It installs the latest release and starts it in the background, then prints the address to open from any
computer or phone on your network.

- **Full screen:** if the Pi has a desktop and a screen, it also opens the solar page full screen at login.
- **Updates:** it updates itself every night around 3 am, and goes back to the previous version if an update
  doesn't start properly.
- **Options:** `... | bash -s -- --help`, for example `--no-kiosk`, `--no-auto-update` or `--port 8081`.
- **Remove:** `sudo /opt/solar-kiosk/install.sh --uninstall`. This keeps the settings; add `--purge` to delete
  them too.
- **Forgot the settings password?** Run `solar-kiosk reset-password` on the Pi.

## Try it without any hardware

```sh
uv sync
uv run solar-kiosk serve           # then open http://localhost:8080 (a demo until set up)
uv run solar-kiosk watch --demo outage --speed 60 --interval 1   # readings as text, sped up
```

Demo scenarios: `sunny`, `evening`, `outage`, `offline` (aGate unreachable), `cloudy`, `check` (the array
making less than the sunlight allows).

## Setting it up

`solar-kiosk serve` runs the solar page on port 8080. Open it from any computer or phone on the home
network. Until it's set up, it shows a demo and an **Open settings** button (and a QR code for phones).

**Step-by-step guide: [docs/setup.md](docs/setup.md).** In short:

1. The first person to open Settings creates a **settings password**. Each computer or phone asks for it once.
2. **Enphase:** make a token on Enphase's website and paste it in, so the app never needs your Enphase
   password. (Your Enphase email and password also work.) The gateway is found automatically.
3. **FranklinWH:** the aGate's address, to read it directly over the home network (needs its Modbus TCP turned
   on), or the email and password from the FranklinWH app.
4. **Tempest:** found automatically.
5. **SEM-Meter** (optional): a login on Home Assistant's MQTT broker. The circuit names come from Home Assistant.
6. Click **Save and start**.

Forgot the settings password? Reset it from the Pi's own screen, or run `solar-kiosk reset-password` on the Pi.

**Security:** solar-kiosk is made for a home network: anyone on it can view the page, and only the settings
password opens Settings. It uses plain HTTP, so **never open its port to the internet**. What's stored, the
risks, and why we accept them for a home app: [docs/security.md](docs/security.md).

The Pi must be on the same home network as the Enphase gateway and the Tempest hub.

## Tests

```sh
uv run pytest
```

## Libraries

- [pyenphase](https://github.com/pyenphase/pyenphase) (MIT): the Enphase gateway, as used by Home
  Assistant.
- [franklinwh](https://github.com/richo/franklinwh-python) (MIT): the FranklinWH cloud API, which is
  unofficial and may change without notice.
- [aiomqtt](https://github.com/empicano/aiomqtt) (BSD-3-Clause), with
  [paho-mqtt](https://github.com/eclipse-paho/paho.mqtt.python) (EPL-2.0 or BSD-3-Clause): listening to the
  SEM-Meter on an MQTT broker.

## License

MIT. See [LICENSE](LICENSE).
