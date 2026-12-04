"""Builds a Poller from the settings (real devices) or from a demo scenario."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config as cfg
from .daily import DailySolar
from .discover import FoundGateway, find_enphase
from .poller import Poller
from .sources import tempest
from .sources.tempest import TempestState
from .store import Store


def build_demo(scenario: str = "sunny", speed: float = 1.0, interval: float = 15) -> Poller:
    from .sources.demo import DemoEnphase, DemoFranklin, DemoMeter, DemoSystem, past_days

    system = DemoSystem(scenario, speed=speed)
    weather = TempestState(clock=system.clock)
    daily = DailySolar(None)
    daily.update(system.midnight_lifetime_wh, 0.0, system.midnight)  # as if running since midnight
    for ts, v in system.samples:  # and the morning's peak
        daily.update(system.midnight_lifetime_wh, v["solar_w"], datetime.fromtimestamp(ts, system.midnight.tzinfo))
    store = Store(None)  # made-up history, in memory only
    store.prefill([*past_days(system), system.today()], system.samples[:-1])

    def broadcast() -> None:
        for msg in system.tempest_messages():
            weather.handle(msg)

    return Poller(
        enphase=DemoEnphase(system),
        franklin=DemoFranklin(system),
        tempest=weather,
        daily=daily,
        interval_s=interval,
        clock=system.clock,
        before_tick=broadcast,
        store=store,
        circuits=DemoMeter(system),
    )


async def build_live(c: cfg.Config, config_path: Path | None = None, interval: float | None = None,
                     on_change: Callable[[cfg.Config], Any] | None = None) -> tuple[Poller, list]:
    """A Poller for the real devices, plus things to close when it stops (the Tempest and SEM-Meter listeners).

    When the Enphase gateway is found at a new address, the settings are saved (if config_path is
    given) and on_change is told.
    """
    from .sources.agate_modbus import AGateModbus
    from .sources.enphase import EnphaseGateway
    from .sources.franklin import FranklinCloud
    from .sources.semmeter import Listener, MeterState

    enphase = franklin = weather = meter = None
    closers = []
    current = c

    def remember(gw: FoundGateway) -> None:
        nonlocal current
        current = current.with_enphase(host=gw.host, serial=gw.serial)
        if config_path is not None:
            cfg.save(current, config_path)
        if on_change:
            on_change(current)

    if c.enphase:
        # with a pasted token there's nothing to cache: it's already in the secrets file
        cache = None if c.enphase.uses_token else c.state_dir / "enphase-token"
        enphase = EnphaseGateway(c.enphase.host, c.enphase.username, c.enphase.password,
                                 cache, serial=c.enphase.serial, token=c.enphase.token,
                                 discover=find_enphase, on_found=remember)
    if c.franklin and c.franklin.uses_modbus:
        franklin = AGateModbus(c.franklin.host)
    elif c.franklin:
        franklin = FranklinCloud(c.franklin.email, c.franklin.password, c.franklin.gateway_id)
    if c.tempest.enabled:
        weather = TempestState(c.tempest.serial)
        closers.append(await tempest.listen(weather, port=c.tempest.port))
    if c.circuits:
        meter = MeterState(c.circuits.serial)
        closers.append(Listener(meter, c.circuits.host, c.circuits.port, c.circuits.username, c.circuits.password))
    poller = Poller(
        enphase=enphase,
        franklin=franklin,
        tempest=weather,
        daily=DailySolar(c.state_dir / "solar-baseline.json"),
        store=Store(c.state_dir / "history.sqlite"),
        interval_s=interval or (c.enphase.poll_s if c.enphase else 15),
        franklin_interval_s=c.franklin.poll_s if c.franklin else cfg.CLOUD_POLL_S,
        enphase_missing=c.enphase_missing,
        franklin_missing=c.franklin_missing,
        circuits=meter,
    )
    return poller, closers
