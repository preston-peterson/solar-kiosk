# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.1] - 2026-12-05

Fixes from the primary user's first days with 0.5.0.

### Fixed

- With an aGate read over Modbus, the power flow could show figures that don't add up. In one case the grid
  brought in 6.9 kW and the battery "powered the home" with 6.8 kW, while the home used 9.0 kW. The figures are
  now checked against each other on every reading:
  - When the aGate's own grid meter makes them add up, its grid figure is used.
  - When solar and grid already cover the home, and both grid meters agree, the battery shows as idle.
  - Either way, the log gets a note at most every 10 minutes. The Battery page's totals use the corrected
    figure too.
- The Panels page's "Needs a look" row ran off its card when many panels were low. Three or more now show as a
  count. They're still marked in the grid.
- The Circuits page cut long circuit names short on big screens. The name column now grows with the card, up
  to about twice its old width.

## [0.5.0] - 2026-12-03

The solar page can now show a Fusion Energy SEM-Meter's circuits, which the primary user asked for: a Circuits
page with what each circuit in the breaker panel is using now and used today, against the whole home's use.

### Added

- A **Circuits** page in Rotating pages, after Battery, for 12 seconds, once a SEM-Meter is set up (see
  `docs/mockups/kiosk-layouts.html`, approved by the primary user). On the left, the whole home's use now, then
  each circuit's, biggest first, and what's not on the meter; on the right, today's whole home, the five
  circuits that used the most and their share, and the rest. The header shows whether the meter is live.
- **Circuits (SEM-Meter)** in Settings: the MQTT broker's address (`homeassistant.local` by default), a login,
  and a **Test** button that lists the circuits it hears. The circuit names and each circuit's multiplier come
  from the descriptions Home Assistant keeps on the broker, so there's nothing to type for each circuit. The
  app only listens: it never publishes to the broker. Steps: `docs/setup.md`; making a login that can only read
  the meter: `docs/security.md`.
- `[circuits]` in the config file (the broker's `host`, `port` and the meter's `serial`) and in the secrets
  file (`username`, `password`). Each circuit's total for each day is kept in the history file.
- `/api/now` now includes `circuits` (each circuit's power now) and `today.circuits` (each circuit's energy
  today, and the whole home's over the same minutes). The demo has a made-up meter too.

### Changed

- The whole home's use still comes from the Enphase gateway and the aGate, not the meter's mains clamps, which
  with solar also see what's sold to the grid.
- A new dependency: aiomqtt (with paho-mqtt).

## [0.4.0] - 2026-12-01

The solar page now comes in the two layouts the primary user asked for, chosen in Settings: Rotating pages (the
default), where Now, Today, Battery, History and Panels take turns, or Tiles + chart, where everything stays on
one screen. A new Battery page shows what the battery did today.

### Added

- A choice of two layouts for the solar page, in Settings under **Solar page layout** (see
  `docs/mockups/kiosk-layouts.html`, approved by the primary user). Saving switches every screen showing the
  solar page within a few seconds, without restarting the readings.
  - **Rotating pages**, the default: Now (the power flowing between solar, home, grid and battery, with backup
    time, self-powered and excess) for 12 seconds; Today (the day's power and battery charts, and the totals for
    today, this week, this month and this year, 6 seconds each) for 24; Battery for 12; History (the last 7 days)
    and Panels (each solar panel) for 6 each. Tap a page to stay on it for a minute.
  - **Tiles + chart**: solar, home use, the grid and the battery across the top, today's power and battery
    charts, backup time and today's excess. Nothing moves.
- A Battery page: its charge and what it's doing, today's charge chart, how long it would last in an outage, and
  what it charged and gave the home today, with its lowest and highest charge. `/api/history` now includes
  these as `battery`.
- `[display] layout` in the config file (`"pages"` or `"tiles"`), and `?layout=` in the page's address to try a
  layout on one screen without changing the setting.

### Changed

- The solar page's 0.3.0 design (five figures always on screen, with pages turning below) is replaced by the two
  layouts above. A config file from before this keeps working and starts on Rotating pages.
- Saving settings that change only the layout or the units no longer restarts the readings.

## [0.3.0] - 2026-12-01

The solar page now has its finished design: five figures always on screen, and four pages that take turns
below them, with charts of today and the last week. The app now keeps an energy history on the Pi, so it can
show totals for today, this week, this month and this year.

### Added

- The solar page in its chosen design (see `docs/mockups/kiosk-mix.html`):
  - Five figures always on screen: solar, home use, the grid (importing or exporting, with today's totals in and
    out, and "Down" in an outage), the battery, and today's excess.
  - Below them, four pages take turns: Power (today's chart, and a card that shows the totals for today, this
    week, this month and this year, 6 seconds each) for 24 seconds, then Battery (today's charge, and how long
    it would last in an outage), Panels (each solar panel) and Week (the last 7 days), 6 seconds each. Tap a
    page to stay on it for a minute.
  - The Tempest's weather along the bottom, and a settings button in the corner.
  - It fits a 10 to 16 inch touchscreen, a tablet or a computer; on a phone it scrolls and the pages are tabs.
    Dark, or light with `?theme=light`.
- An energy history (`history.sqlite` in the state folder): today's solar, home use, and energy bought and sold,
  5-minute averages for the charts, and a total for each day. It writes once every 5 minutes, and a restart keeps
  today's totals. `/api/history` serves it to the page.
- Reading the aGate directly also gives the battery's size, for the backup estimate.
- The demo has a made-up history, so every page shows something before setup.

## [0.2.0] - 2026-12-01

The battery can now be read straight from the aGate over the home network, and Enphase connects with a token
instead of a password, so the app can run without either company's login. The solar page is still the simple
placeholder from 0.1.0.

### Added

- Enphase now connects with a token you make on Enphase's own website, so the app never needs your Enphase
  password. The settings page walks through it step by step and finds the gateway's serial number for you. A
  token lasts a year, and the solar page reminds you a month before it runs out. Email and password still work.
- Every device on the settings page now has numbered, step-by-step instructions, and a new guide,
  `docs/setup.md`, covers setup from start to finish, with what to do about each error message.
- `solar-kiosk check-agate ADDRESS`: reads a FranklinWH aGate directly over Modbus TCP (no login, read-only),
  and shows what solar-kiosk would make of it, to check against the FranklinWH app before switching over. It
  never prints the serial number. The reader behind it only ever sends Modbus read requests.
- The battery can be read straight from the FranklinWH aGate over the home network (Modbus TCP), with no login
  and no internet, every 15 seconds. The settings page offers it first, with numbered steps, and the FranklinWH
  account still works for aGates without Modbus TCP turned on. Choosing it deletes a saved FranklinWH email and
  password. `docs/security.md` explains the trade-off: Modbus TCP has no password of its own.

### Fixed

- After saving, reopening Settings showed Enphase and FranklinWH as switched off until the app restarted, and
  saving again would really have switched them off.
- On a Raspberry Pi 4 or 5 running the 32-bit Raspberry Pi OS, the installer now stops straight away and says it
  needs the 64-bit one. Before, it took the 64-bit path and failed partway through with a confusing error.

## [0.1.0] - 2026-11-21

First release. The installer, the settings page and the device readers are complete. The solar page itself is a
simple placeholder while its final layout is chosen.

### Added

- `install.sh`: a one-line install on Raspberry Pi OS (64-bit):
  - The one-line command fetches `install.sh` from the latest release. The installer installs only published
    releases, checked against `SHA256SUMS`, with hash-locked, ready-built Python packages and a uv download
    checked against a pinned hash.
  - It runs as a dedicated system user in a hardened systemd service (`systemd-analyze security`: 1.1, OK), and
    keeps settings in `/var/lib/solar-kiosk`.
  - Nightly updates (around 3 am) with a health check and automatic rollback.
  - An optional full-screen browser on the Pi's own display.
  - Uninstall; `--purge` removes the settings too.
- Readers for the Enphase IQ Gateway (local, via pyenphase), the FranklinWH aGate (FranklinWH cloud, via
  franklinwh) and the WeatherFlow Tempest (local UDP broadcast).
- Rules for combining the readings (which source to trust for solar, home use and grid), today's solar from the
  gateway's lifetime counter, and login back-off so a wrong password can't lock an account.
- Automatic discovery: the Enphase gateway over mDNS (and again if its address changes), the aGate from the
  FranklinWH account, and the Tempest from its broadcast.
- A demo mode with six scenarios, used until the app is set up.
- `solar-kiosk serve`: the solar page and a settings page with a Connect test for each device and plain-English
  results.
- A settings password, created by the first visitor and stored only as a scrypt hash. It can be reset from the
  Pi's own screen or with `solar-kiosk reset-password`.
- `solar-kiosk watch`: readings printed as text.
- `/api/health`, which reports the running version.
- Security and privacy notes: `docs/security.md`.
- HTML mockups for review: the kiosk screen (`docs/mockups/kiosk-mockups.html`: four layouts, six scenarios,
  light and dark) and six logo ideas (`docs/mockups/logo-mockups.html`).
- GitHub Actions: the tests run on Python 3.11 and 3.13 for every push. Pushing a `vX.Y.Z` tag runs the tests,
  then publishes a release with the wheel, the source archive, the locked requirements, `install.sh` and
  `SHA256SUMS`.

[Unreleased]: https://github.com/preston-peterson/solar-kiosk/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/preston-peterson/solar-kiosk/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/preston-peterson/solar-kiosk/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/preston-peterson/solar-kiosk/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/preston-peterson/solar-kiosk/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/preston-peterson/solar-kiosk/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/preston-peterson/solar-kiosk/releases/tag/v0.1.0
