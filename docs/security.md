# Security and privacy

solar-kiosk is built for one place: **your home network**. Like a printer or a smart TV, it trusts the
people and devices on that network to look at it, and it keeps its **settings** behind a password. This page
explains what it stores, how the logins are protected, the risks that remain, and why we think they're
reasonable for a home app. It also covers how to reduce them further if you want to.

## The short version

- Anyone on your home network can **view** the solar page. Only someone with the **settings password** can
  change settings or logins.
- For Enphase, the recommended setup uses a **token you make on Enphase's own website**, so your Enphase
  password never reaches the app. For FranklinWH, the recommended setup reads the aGate **directly over your
  home network**, with no login at all. (The FranklinWH app's login works too.)
- Whatever you enter is stored **on the Pi only**, in a file that only the app can read. Logins are sent only
  to Enphase and FranklinWH, over encrypted connections. The Enphase token is sent only to your gateway, on
  your home network.
- The settings password itself is **never stored**, only a scrambled form of it (a hash).
- The page uses plain `http://`, not `https://`, so things typed into it are **not encrypted** on your home
  network. That's normal for home devices, and it's the main reason this app must **never be opened to the
  internet**.
- The app only **reads** your equipment. It never changes battery, inverter or grid settings. With a SEM-Meter,
  it signs in to your MQTT broker with a login of its own and only listens; it never publishes anything.

## What it stores, and where

When installed with `install.sh`, the app runs as its own system user, `solar-kiosk`, which has no login and no
password. Its files live in `/var/lib/solar-kiosk/`, a folder only that user can open (mode 700). Not even the
Pi's desktop user can read them without administrator rights. (Run straight from the source code instead, the
same files sit in `~/.config/solar-kiosk/` and `~/.local/state/solar-kiosk/`.)

| File (installed on a Pi) | What's in it | Who can read it |
|---|---|---|
| `/var/lib/solar-kiosk/config/solar-kiosk/secrets.toml` | The Enphase token, or the Enphase email and password if you chose those instead; the FranklinWH email and password, if you chose the FranklinWH account; the MQTT broker's username and password, with a SEM-Meter | Only the `solar-kiosk` user (file mode 600) |
| `/var/lib/solar-kiosk/config/solar-kiosk/auth.json` | The settings password **as a scrypt hash** (never the password), and the current sign-in key | Only `solar-kiosk` (600) |
| `/var/lib/solar-kiosk/state/solar-kiosk/history.sqlite` | The energy history: 5-minute averages of solar, home use, grid, battery and sunlight for about a year, and a total for each day; with a SEM-Meter, each circuit's name and total for each day. No logins. | Only `solar-kiosk` (inside its 700 folder) |
| `/var/lib/solar-kiosk/state/solar-kiosk/enphase-token` | Only with an Enphase email and password: the token Enphase issued, cached so the app doesn't sign in to Enphase on every start. Deleted when you switch to a token. | Only `solar-kiosk` (600) |
| `/var/lib/solar-kiosk/config/solar-kiosk/config.toml` | The gateway's, the aGate's and the MQTT broker's addresses, serial numbers, units, the page's layout: no passwords | Only `solar-kiosk` (inside its 700 folder) |

The program itself is in `/opt/solar-kiosk/`, owned by root, so the app can't modify its own code. The service
also runs with systemd's protections:

- it can only write to its own folder
- it can't see users' home folders, hardware devices or other programs running on the Pi
- it has no special system rights, can't gain new ones, and can't make the system calls only administrators
  need

systemd's own check (`systemd-analyze security solar-kiosk`) rates the service 1.1 on its 0 to 10 exposure
scale, where lower is safer. What's left is the network access the app needs to do its job.

The app writes these files itself; nobody has to edit them. It refuses to start if the logins file becomes
readable by other users. Files are replaced whole, so a power cut can't leave one half-written.

## Who can do what

| Who | Can |
|---|---|
| Anyone on your home network | View the solar page: live power, today's chart, the totals for today, this week, month and year, the last 7 days, the weather and, with a SEM-Meter, each circuit's use. See the settings page's password prompt. |
| Someone with the settings password | Change the logins and other settings. They still can't see saved passwords: the page only says one is saved. |
| Someone at the Pi's own screen | Reset the settings password (see below). |
| Someone with administrator rights on the Pi, or its SD card | Everything, including reading the Enphase and FranklinWH logins. |

## How sign-in works

**The settings password**

- The first person to open Settings after installing creates it. It needs at least 8 characters.
- It's stored as a scrypt hash with a random salt, never as the password itself.
- Each browser that enters it gets a cookie holding a random sign-in key, so it doesn't ask again. The cookie
  can't be read by page scripts (`HttpOnly`) and isn't sent with requests from other websites
  (`SameSite=Strict`).
- Changing the password creates a new sign-in key, which **signs out every other computer and phone**.
- After 5 wrong passwords, it waits 15 minutes before accepting more tries.
- **Forgot it?** Reset it from the Pi's own screen (the reset button appears only there), or run
  `solar-kiosk reset-password` on the Pi. The next person to open Settings then creates a new one.

**Signing in to Enphase**

Current gateways (firmware 7 or later) only answer apps that show them a token. There are two ways to get one:

- **A token you make yourself (recommended).** You sign in on Enphase's own website
  (entrez.enphaseenergy.com), make a token for your gateway, and paste it into Settings. Your Enphase password
  goes only to Enphase, never to the app.
  - The app sends the token only to your gateway, on your home network.
  - It's made for your gateway, and it doesn't contain your password. Anyone who copies it could read your
    gateway until it runs out, so it gets the same care as a password.
  - A token made with a homeowner's account lasts one year. The app reads its expiry date and shows a
    reminder on the solar page a month before. Tokens made with an installer's account last only 12 hours,
    so the settings page won't accept them.
  - Switching to a token deletes the Enphase email and password from the Pi, if they were saved.
- **Your Enphase email and password.** The app uses them over HTTPS to get a token from Enphase, then talks
  only to the gateway and reuses the token until it expires. It renews the token by itself, so nobody has
  to remember. This doesn't work for accounts that ask for a code from a phone when signing in.

**Reading the FranklinWH aGate**

There are two ways:

- **On your home network (recommended, if Modbus TCP is on).** The app reads the aGate itself, over the
  aGate's Modbus TCP connection. There's no login, and nothing leaves your home.
  - The app only ever sends Modbus **read** requests: its code has no way to write, so it can't change any of
    the aGate's settings.
  - Modbus TCP has no password of its own. See risk 9 below.
  - Choosing this deletes the FranklinWH email and password from the Pi, if they were saved.
- **Your FranklinWH login.** The battery is read through FranklinWH's cloud: the same service, and the same
  login, as the FranklinWH app. It's sent over HTTPS.
- FranklinWH's service sends a scrambled form of the password (an MD5 hash). That hash works as well as the
  password itself, so it gets the same care.
- This service is **unofficial and undocumented**, so FranklinWH could change it without notice.

**Protecting your accounts from lock-outs**

- The settings page's Connect buttons allow 3 failed logins per service in 15 minutes.
- While running, the app waits 5 minutes (Enphase) or 10 minutes (FranklinWH) after a failed login before
  trying again.
- Both limits stop a wrong password from getting your account locked.

## Known risks, and why we accept them

These are deliberate trade-offs for a device that sits in a home and has to keep running with nobody
looking after it.

**1. The page uses plain HTTP on your home network.**

- **Risk:** the settings password, the device logins and the Enphase token (when typed into Settings), and
  the sign-in cookie, cross your home network unencrypted. Someone already on your network, with the right tools, could capture them.
- **Why it's acceptable:** the traffic never leaves your home. Your Wi-Fi encrypts it over the air, and your
  router keeps the internet out. Proper HTTPS on a home device needs a certificate that browsers would warn
  about, and asking non-technical people to click past security warnings teaches a worse habit.
- **To reduce it:**
  - type the logins on the kiosk's own touchscreen, where they never cross the network
  - keep visitors on a guest Wi-Fi
  - change the settings password if you think someone untrusted has been on your network

**2. The device logins and the Enphase token are stored unencrypted on the Pi.**

- **Risk:** anyone who gets the SD card, or a login on the Pi, can read what's saved: the Enphase token (or
  your Enphase login), and your FranklinWH login, if you use it.
- **Why it's acceptable:** the app has to start by itself after a power cut. Encrypting the logins would mean
  keeping the key on the same card, which protects nothing. File permissions keep them away from other users
  on the Pi. This is how most home automation software stores logins.
- **To reduce it:**
  - use an Enphase token instead of your Enphase password: then the Pi holds no Enphase password at all
  - read the aGate on your home network: then the Pi holds no FranklinWH login at all
  - keep the Pi inside your home
  - use a password for Enphase and FranklinWH that you don't use anywhere else
  - give your own login on the Pi a strong password: anyone with administrator rights on the Pi can read the logins
  - if the Pi or its card is lost or stolen, change your FranklinWH and Enphase passwords, if they were saved

**3. Anyone on your network can view the solar page.**

- **Risk:** energy use hints at when people are home or away, and the page shows it to everyone on your
  network: today's power chart and the last 7 days, as well as right now.
- **Why it's acceptable:** viewing is the point: family members' computers and the kiosk screen shouldn't
  need a password just to look. Everyone on your network is someone you let on.
- **To reduce it:** keep guests on a guest network that can't reach your other devices.

**4. The first visitor creates the settings password.**

- **Risk:** between installing and setting up, someone else on your network could open Settings first and
  create the password.
- **Why it's acceptable:** that window is short and inside your home. If it happens, you'll notice: Settings
  asks for a password you don't know.
- **To reduce it:** open Settings right after installing. If someone else got there first, reset the
  password from the Pi's own screen.

**5. Anyone at the Pi's own screen can reset the settings password.**

- **Why it's by design:** standing at the device is proof of being in the home, just like the reset button on
  a router. It's how someone who forgot the password gets back in without a technician. (Strictly, the reset is allowed for any request that comes from the Pi itself, including programs running on
  it. That's the same circle of trust as the people who can sit at it.)

**6. A browser stays signed in for a long time.**

- **Risk:** a lost or stolen laptop or phone stays signed in to Settings.
- **To reduce it:** change the settings password. That signs out every other browser.

**7. The connection to the Enphase gateway is encrypted, but the gateway's identity isn't checked.**

- **Risk:** the gateway uses a certificate it signed itself, which can't be verified. In principle, a device
  on your network pretending to be the gateway could receive the access token.
- **Why it's acceptable:** that would need someone already inside your home network, actively attacking it.
  The token only reads data from your own gateway.

**8. With a FranklinWH account, the battery readings depend on FranklinWH's cloud.**

- **Risk:** if FranklinWH's service is down or changes, the battery readings stop. The solar, home and grid
  readings from the Enphase gateway keep working.
- **To avoid it:** read the aGate on your home network instead.

**9. The aGate's Modbus TCP connection has no password.**

- **Risk:** once Modbus TCP is turned on, any device on your home network can read the aGate's figures
  through it, and may be able to change some of its settings. Modbus has no sign-in, and the SunSpec standard
  the aGate follows includes settings that can be written.
- **Why it's acceptable:** solar-kiosk doesn't turn Modbus TCP on, and it only ever reads. Turning it on is
  your installer's or FranklinWH's job, and many owners already have it on for Home Assistant. It can only be
  reached from inside your home network, by devices you let on.
- **To reduce it:**
  - **never forward port 502 on your router**
  - keep guests, and gadgets you don't trust, on a guest network that can't reach the aGate
  - if you'd rather not have Modbus TCP on, use the FranklinWH account instead, and ask your installer to
    leave it off

**10. Updates install themselves overnight.**

- **What's checked:**
  - The one-line command downloads `install.sh` from the **latest published release**, and the installer and
  the nightly update only install published releases, never work in progress.
  - Every downloaded file must match the release's `SHA256SUMS`.
  - Each Python package must match the hash locked for that release, and only ready-built packages are
    accepted, so nothing is compiled on the Pi.
  - The `uv` installer it downloads must match a hash written into `install.sh` itself.
  - If a new version doesn't start properly, the Pi goes back to the previous version by itself and doesn't
    retry the broken one.
- **Risk:** the checksums come from the same GitHub release as the files. They catch damaged or swapped
  downloads, but not someone who has taken over the project's GitHub account and published a bad release.
- **Why it's acceptable:** that account is protected with two-factor sign-in, and `main` can't be rewritten or
  force-pushed. The trade-off is that fixes, including security fixes, reach every Pi within a day, without
  anyone having to remember to update.
- **To reduce it:** turn nightly updates off (`sudo /opt/solar-kiosk/install.sh --no-auto-update`) and update
  by hand after reading the release notes.

**11. With a SEM-Meter, the circuits are read over plain MQTT, and the page shows them to the home network.**

- **Risk:** the broker login and the meter's readings cross the home network unencrypted (MQTT on port 1883,
  like the meter itself and most home setups). And a circuit's power says what's happening at home: the oven
  on, the dryer running, lights out in the bedrooms. Anyone who can view the solar page can see that.
- **Why it's acceptable:** the meter already sends the same readings unencrypted to the broker, so the solar
  app adds no new exposure of them. The login is one made only for the solar app, so it can be changed or
  removed without touching anything else. The page is only reachable on the home network.
- **To reduce it:** give the solar app a login that can only read the meter (below). Leave the SEM-Meter off in
  Settings if you'd rather the solar page didn't show circuits.

## A SEM-Meter's circuits

The solar app reads the meter from the MQTT broker it sends to, usually the **Mosquitto broker** add-on in Home
Assistant. Use a login made only for it, under **Logins** in the add-on's **Configuration** (see
[setup.md](setup.md#5-circuits-sem-meter)): a Home Assistant user account works too, but it can also sign in to
Home Assistant itself.

The app subscribes to two topics, and never publishes:

- `SEMMETER/+/HA`: the meter's readings, about every 2 seconds.
- `homeassistant/sensor/+/config`: Home Assistant's sensor descriptions, kept on the broker, which hold each
  circuit's name and multiplier. The app skips every one that isn't the meter's.

By default, any login on the broker can read and write every topic. To let the solar app's login only **read**
those, turn on the add-on's access lists. Be careful: once they're on, **every login needs a line**, or what
uses it stops working, including Home Assistant itself and the SEM-Meter.

1. In the add-on's **Configuration**, turn on **customize** (in YAML: `customize: {active: true, folder:
   mosquitto}`).
2. Create the file `/share/mosquitto/acl.conf` (with the **File editor** or **Samba share** add-on), holding
   one line:

   ```text
   acl_file /share/mosquitto/accesscontrollist
   ```

3. Create `/share/mosquitto/accesscontrollist`. Home Assistant needs `homeassistant` and `addons`. Add a line for
   the login the SEM-Meter itself uses (in its app's MQTT settings), and for any other device or app that uses
   the broker:

   ```text
   user addons
   topic readwrite #

   user homeassistant
   topic readwrite #

   user the-meters-login
   topic readwrite #

   user solar-kiosk
   topic read SEMMETER/#
   topic read homeassistant/sensor/#
   ```

4. Restart the broker. Check Home Assistant still shows the meter's circuits, then click **Test** in the solar
   app's Settings.

The solar app's login can then read the meter and the sensor descriptions, and nothing else. It can't publish
anywhere: a message it tried to send would be dropped. (This setup was tested with Mosquitto 2.0.)

## Never put it on the internet

solar-kiosk is not built to face the internet: no HTTPS, no protection against password guessing at internet
scale. **Don't forward its port (8080) on your router.** To see it away from home, use a VPN that puts your
phone back on your home network (for example WireGuard or Tailscale). The same goes for the aGate's Modbus
port (502), if it's on: never forward it.

## What it never does

- **Never changes your equipment.** It only reads; it never changes battery mode, reserve, circuits or grid
  settings. Over Modbus it only ever sends read requests.
- **Never sends your data anywhere** except to Enphase and FranklinWH (only with a FranklinWH account), to
  read your own systems, and to GitHub, to check for updates. With a SEM-Meter, it only sends your MQTT broker
  its login and the two topics it listens to.
- **Never publishes to your MQTT broker.** There's no tracking or telemetry.
- **Never writes passwords or tokens to its logs,** even with verbose logging on: the device libraries' detailed
  logging is always switched off.
- **Never shows saved passwords** in the settings page or sends them back to a browser.

## The managed kiosk (planned)

The ready-made Pi image will also:

- ship with no default password
- keep remote login (SSH) off unless you turn it on
- install operating-system security updates automatically
- update solar-kiosk every night, rolling back by itself if an update doesn't start properly

## Reporting a security problem

Please use GitHub's private vulnerability reporting on this repository (the **Security** tab, then
**Report a vulnerability**), rather than a public issue.
