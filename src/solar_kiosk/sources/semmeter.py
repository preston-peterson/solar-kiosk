"""Fusion Energy's SEM-Meter: each circuit's power, from the messages it sends to an MQTT broker (usually the
Mosquitto broker in Home Assistant). This only listens: it never publishes anything to the broker.

The meter sends one JSON message about every 2 seconds, on SEMMETER/<serial>/HA. Its "sense" list has one entry
per clamp, then one per phase of the mains (not used here: with solar, the mains also carry what's sold to the
grid). Each entry is, for one clamp:
  [volts × 10, amps × 100, watts × 100, kWh in × 1000, kWh out × 1000]
A 240-volt circuit measured with one clamp counts double: its multiplier is 2.

The names and multipliers come from Home Assistant's discovery messages, which the community's setup script for
the meter leaves on the broker (retained): one per clamp, on homeassistant/sensor/<serial>_channel_<N>_power/config,
named "<circuit> Power", with a value_template that applies the multiplier. Without them, the clamps are called
"Circuit 1" to "Circuit 16" and counted once.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from ..models import Circuit, CircuitsReading

log = logging.getLogger(__name__)

CLAMPS = 16
METER_TOPIC = "SEMMETER/+/HA"
NAMES_TOPIC = "homeassistant/sensor/+/config"
STALE_AFTER = timedelta(seconds=60)  # it sends every 2 s
QUIET_AFTER = timedelta(seconds=30)  # connected this long without a message from the meter: say so
WATTS = 2  # the field in each clamp's entry
_DISCOVERY = re.compile(r"(?P<serial>[^/]+)_channel_(?P<n>\d{1,2})_power")
_MULTIPLIER = re.compile(r"multiply\(\s*0?\.01\s*\*\s*(?P<m>\d+(?:\.\d+)?)\s*\)")
_POWER = re.compile(r"\s*power\s*$", re.IGNORECASE)


def _number(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


class MeterState:
    """Keeps the latest message from each meter on the broker, and the circuit names it's told."""

    def __init__(self, serial: str = "", clock: Callable[[], datetime] = lambda: datetime.now().astimezone()) -> None:
        self.serial = serial  # only needed when more than one meter sends to the broker
        self._clock = clock
        self._latest: dict[str, tuple[datetime, list]] = {}
        self._names: dict[str, dict[int, tuple[str, float]]] = {}  # serial → clamp → (name, multiplier)
        self.error: str | None = None  # why the broker can't be read, in plain words
        self.connected_at: datetime | None = None

    # --- messages in -------------------------------------------------------------------------------

    def handle(self, topic: str, payload: bytes | str) -> None:
        parts = topic.split("/")
        try:
            if len(parts) == 3 and parts[0] == "SEMMETER" and parts[2] == "HA":
                sense = json.loads(payload).get("sense")
                if isinstance(sense, list):
                    self._latest[parts[1]] = (self._clock(), sense)
            elif len(parts) == 4 and parts[:2] == ["homeassistant", "sensor"] and parts[3] == "config":
                self._discovery(parts[2], payload)
        except (ValueError, TypeError, AttributeError) as exc:
            log.debug("Ignoring a message on %s: %s", topic, exc)

    def _discovery(self, object_id: str, payload: bytes | str) -> None:
        found = _DISCOVERY.fullmatch(object_id)
        if not found:
            return  # another of Home Assistant's sensors
        serial, clamp = found["serial"], int(found["n"])
        if not 1 <= clamp <= CLAMPS:
            return
        if not payload:  # the sensor was removed
            self._names.get(serial, {}).pop(clamp, None)
            return
        conf = json.loads(payload)
        state = str(conf.get("state_topic", "")).split("/")
        if len(state) == 3 and state[0] == "SEMMETER":
            serial = state[1]
        name = _POWER.sub("", str(conf.get("name") or "")).strip() or f"Circuit {clamp}"
        mult = _MULTIPLIER.search(str(conf.get("value_template", "")))
        self._names.setdefault(serial, {})[clamp] = (name, float(mult["m"]) if mult else 1.0)

    def connected(self) -> None:
        self.connected_at, self.error = self._clock(), None

    def failed(self, why: str) -> None:
        self.connected_at, self.error = None, why

    # --- what the page shows -----------------------------------------------------------------------

    def meters(self) -> list[str]:
        """The serial numbers of the meters heard from, newest message first."""
        return [s for s, _ in sorted(self._latest.items(), key=lambda kv: kv[1][0], reverse=True)]

    def names(self, serial: str) -> dict[int, tuple[str, float]]:
        return dict(self._names.get(serial, {}))

    def reading(self) -> CircuitsReading | None:
        """Each circuit's power now, or None if the meter hasn't been heard from in the last minute."""
        serial = self.serial or next(iter(self.meters()), "")
        if serial not in self._latest:
            return None
        when, sense = self._latest[serial]
        if self._clock() - when > STALE_AFTER:
            return None
        names = self._names.get(serial) or {n: (f"Circuit {n}", 1.0) for n in range(1, min(CLAMPS, len(sense)) + 1)}
        circuits = []
        for clamp, (name, mult) in sorted(names.items()):
            entry = sense[clamp - 1] if clamp <= len(sense) else None
            raw = _number(entry[WATTS]) if isinstance(entry, list) and len(entry) > WATTS else None
            if raw is not None:
                circuits.append(Circuit(clamp, name, round(raw * 0.01 * mult, 1)))
        return CircuitsReading(when, serial, tuple(circuits))

    def problem(self) -> str | None:
        """Why there's no reading, in plain words, or None while there is one (or it's still starting)."""
        if self.reading() is not None:
            return None
        if self.error:
            return self.error
        if self.connected_at is not None and self._clock() - self.connected_at > QUIET_AFTER:
            if self.serial and self._latest and self.serial not in self._latest:
                return f"The broker has messages from a SEM-Meter, but not from {self.serial}. Open Settings to pick it."
            return "Connected to the broker, but the SEM-Meter isn't sending anything to it."
        return None


def describe(exc: BaseException, host: str, port: int) -> tuple[str, str]:
    """A broker problem in plain words, and what kind: "login", "broker" (nothing listening), or "address"."""
    import aiomqtt

    if isinstance(exc, aiomqtt.MqttCodeError):
        rc = getattr(exc.rc, "value", exc.rc)
        if rc in (4, 5, 134, 135):  # Mosquitto says "not authorised" (5) for a wrong password
            return "The broker didn't accept that username and password.", "login"
    text = str(exc)
    if "Name or service not known" in text or "nodename nor servname" in text or "resolution" in text:
        return f"Couldn't find {host} on the home network.", "address"
    if "refused" in text.lower():
        return f"{host} is there, but nothing is listening for MQTT on port {port}.", "broker"
    if "timed out" in text.lower():
        return f"No answer from {host}.", "address"
    return f"Couldn't read the broker at {host}: {text or type(exc).__name__}", "address"


def client(host: str, port: int, username: str, password: str):
    """An MQTT client that only listens. A random client ID, so it never pushes another session off."""
    import aiomqtt

    return aiomqtt.Client(host, port, username=username or None, password=password or None,
                          identifier=f"solar-kiosk-{secrets.token_hex(4)}", keepalive=30, timeout=10)


class Listener:
    """Feeds the broker's messages into a MeterState until closed, reconnecting after any problem."""

    def __init__(self, state: MeterState, host: str, port: int, username: str = "", password: str = "", *,
                 make_client: Callable[..., Any] = client, retry_s: tuple[float, float] = (5, 60)) -> None:
        self.state, self.host, self.port = state, host, port
        self._login = (username, password)
        self._make_client, self._retry = make_client, retry_s
        self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        import aiomqtt

        wait = self._retry[0]
        while True:
            try:
                async with self._make_client(self.host, self.port, *self._login) as c:
                    await c.subscribe(METER_TOPIC)
                    await c.subscribe(NAMES_TOPIC)
                    self.state.connected()
                    log.info("SEM-Meter: listening on the broker at %s", self.host)
                    wait = self._retry[0]
                    async for msg in c.messages:
                        self.state.handle(str(msg.topic), msg.payload)
                raise aiomqtt.MqttError("the broker closed the connection")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # aiomqtt.MqttError, mostly
                why, _ = describe(exc, self.host, self.port)
                if why != self.state.error:
                    log.warning("SEM-Meter: %s", why)
                self.state.failed(why)
            await asyncio.sleep(wait)
            wait = min(wait * 2, self._retry[1])

    def close(self) -> None:
        self._task.cancel()
