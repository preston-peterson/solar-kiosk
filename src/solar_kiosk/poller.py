"""The polling loop: reads each source on its own schedule, combines them, hands out snapshots."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Protocol, TypeVar

from . import combine
from .daily import DailySolar
from .models import EnphaseReading, FranklinReading, Snapshot, Value
from .sources.semmeter import MeterState
from .sources.tempest import TempestState
from .store import Store

log = logging.getLogger(__name__)

T = TypeVar("T")

FRANKLIN_RETRY = timedelta(seconds=60)  # while the aGate is failing, so timeouts don't pile up
READ_TIMEOUT_S = 20
OUT_OF_STEP_LOG_EVERY = timedelta(minutes=10)  # a note in the log when readings don't add up


class Source(Protocol[T]):
    min_interval_s: float
    description: str

    async def read(self) -> T: ...

    async def close(self) -> None: ...


async def _attempt(read: Callable[[], Awaitable[T]]) -> tuple[T | None, str | None]:
    try:
        return await asyncio.wait_for(read(), READ_TIMEOUT_S), None
    except asyncio.CancelledError:
        raise
    except asyncio.TimeoutError:
        return None, f"no answer in {READ_TIMEOUT_S} s"
    except Exception as exc:
        return None, str(exc) or getattr(exc, "status", "") or type(exc).__name__


def _w(watts: float | None) -> str:
    return "?" if watts is None else f"{watts:.0f}"


class Poller:
    def __init__(
        self,
        *,
        enphase: Source[EnphaseReading] | None,
        franklin: Source[FranklinReading] | None,
        tempest: TempestState | None,
        daily: DailySolar,
        interval_s: float = 15,
        franklin_interval_s: float = 30,
        enphase_missing: str = "Not configured",
        franklin_missing: str = "Not configured",
        clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
        before_tick: Callable[[], Any] | None = None,
        store: Store | None = None,
        circuits: MeterState | None = None,
    ) -> None:
        self.enphase, self.franklin, self.tempest, self.daily = enphase, franklin, tempest, daily
        self.circuits = circuits  # a SEM-Meter, heard through an MQTT broker
        self.store = store or Store(None)  # today's energy and the history for the charts
        self.interval_s = interval_s
        min_franklin = getattr(franklin, "min_interval_s", 0)
        self.franklin_interval = timedelta(seconds=max(franklin_interval_s, min_franklin, interval_s))
        self._enphase_missing = enphase_missing
        self._clock = clock
        self._before_tick = before_tick  # the demo uses this to broadcast its weather
        self._franklin_result: tuple[FranklinReading | None, str | None] = (
            (None, "Waiting for the first reading") if franklin else (None, franklin_missing)
        )
        self._franklin_updated: datetime | None = None
        self._next_franklin: datetime | None = None
        self._errors: dict[str, str | None] = {}
        self._out_of_step, self._out_of_step_logged = 0, None

    async def tick(self) -> Snapshot:
        if self._before_tick:
            self._before_tick()
        started = self._clock()
        poll_franklin = self.franklin is not None and (self._next_franklin is None or started >= self._next_franklin)

        async def missing() -> tuple[None, str]:
            return None, self._enphase_missing

        async def cached() -> tuple[FranklinReading | None, str | None]:
            return self._franklin_result

        (e, e_err), f_result = await asyncio.gather(
            _attempt(self.enphase.read) if self.enphase else missing(),
            _attempt(self.franklin.read) if poll_franklin else cached(),
        )
        self._log_change("Enphase", e_err)
        if poll_franklin:
            self._franklin_result = f_result
            self._log_change("aGate", f_result[1])
            if f_result[0] is not None:
                self._franklin_updated = started
            self._next_franklin = started + (self.franklin_interval if f_result[1] is None else FRANKLIN_RETRY)
        f, f_err = self._franklin_result

        now = self._clock()
        solar = combine.solar(e, f)
        counter_kwh = counter_since = peak_w = peak_time = None
        if e is not None:
            day = self.daily.update(e.solar_lifetime_wh, solar.watts if solar.watts is not None else e.solar_w, now)
            counter_kwh, counter_since, peak_w, peak_time = day.kwh, day.since, day.peak_w, day.peak_time
        today_kwh, today_since = combine.solar_today(counter_kwh, counter_since, f)
        home, grid, battery_w = combine.home(e, f), combine.grid(e, f), f.battery_w if f else None
        if e is not None and poll_franklin and getattr(self.franklin, "realtime", False):
            grid, battery_w, fixed = combine.reconcile(solar, grid, home, battery_w, f)
            if fixed:
                self._log_out_of_step(now, solar, home, e, f, fixed)
        snapshot = Snapshot(
            time=now,
            solar=solar,
            home=home,
            grid=grid,
            battery_w=battery_w,
            soc_pct=f.soc_pct if f else None,
            off_grid=f.off_grid if f else None,
            solar_today_kwh=today_kwh,
            solar_today_since=today_since,
            solar_peak_w=peak_w,
            solar_peak_time=peak_time,
            enphase=e,
            enphase_error=e_err,
            franklin=f,
            franklin_error=f_err,
            franklin_updated=self._franklin_updated,
            weather=self.tempest.weather() if self.tempest else None,
            circuits=self.circuits.reading() if self.circuits else None,
            circuits_error=self.circuits.problem() if self.circuits else None,
        )
        if self.circuits:
            self._log_change("SEM-Meter", snapshot.circuits_error)
        return replace(snapshot, today=self.store.add(snapshot))

    def _log_out_of_step(self, now: datetime, solar: Value, home: Value, e: EnphaseReading, f: FranklinReading,
                         fixed: str) -> None:
        self._out_of_step += 1
        if self._out_of_step_logged and now - self._out_of_step_logged < OUT_OF_STEP_LOG_EVERY:
            return
        log.info("Readings didn't add up, so %s (%d time(s) since the last note): solar %s W, home %s W, "
                 "Enphase grid %s W, aGate grid %s W, aGate battery %s W", fixed, self._out_of_step,
                 _w(solar.watts), _w(home.watts), _w(e.grid_w), _w(f.grid_w), _w(f.battery_w))
        self._out_of_step, self._out_of_step_logged = 0, now

    def _log_change(self, name: str, error: str | None) -> None:
        if self._errors.get(name, "") != error:
            self._errors[name] = error
            if error:
                log.warning("%s: %s", name, error)
            else:
                log.info("%s: reading OK", name)

    async def run(self, on_snapshot: Callable[[Snapshot], Any], *, stop: asyncio.Event | None = None,
                  max_ticks: int | None = None) -> None:
        loop = asyncio.get_running_loop()
        stop = stop or asyncio.Event()
        ticks = 0
        while not stop.is_set():
            began = loop.time()
            on_snapshot(await self.tick())
            ticks += 1
            if max_ticks is not None and ticks >= max_ticks:
                break
            try:
                await asyncio.wait_for(stop.wait(), max(0.0, self.interval_s - (loop.time() - began)))
            except asyncio.TimeoutError:
                pass

    async def close(self) -> None:
        for source in (self.enphase, self.franklin):
            if source is not None:
                await source.close()
        self.store.close()
