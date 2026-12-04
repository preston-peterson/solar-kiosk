"""Energy history in one SQLite file: today's totals, 5-minute averages for the charts, and a total for each day.

Readings are added up in memory as they arrive. Once every 5 minutes the finished 5-minute average and today's
totals go to disk in one small transaction, so an SD card sees few writes. A restart during the day picks
today's totals up again, and a clean stop writes everything first. If the disk fails, that's logged once and
the page keeps working from memory.

Energy is power multiplied by the time between two readings (the trapezoid rule). After a gap longer than
MAX_GAP_S nothing is guessed: those minutes are left out. Solar uses a full-day counter instead when there is
one (the Enphase lifetime counter, or the FranklinWH cloud's own daily total).
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .models import CircuitsToday, EnergyToday, Snapshot

log = logging.getLogger(__name__)

BUCKET_S = 300
MAX_GAP_S = 600
KEEP_DAYS = 400  # 5-minute averages older than this are deleted; the daily totals are kept
LATE_START_S = 600  # a day whose first reading comes later than this after midnight is only partly covered
FIELDS = ("solar_w", "home_w", "grid_w", "battery_w", "soc_pct", "sun_wm2")
PERIODS = ("today", "week", "month", "year")

SCHEMA = """
CREATE TABLE IF NOT EXISTS buckets (
  ts INTEGER PRIMARY KEY,  -- the start of the 5 minutes, in Unix time
  solar_w REAL, home_w REAL, grid_w REAL, battery_w REAL, soc_pct REAL, sun_wm2 REAL
);
CREATE TABLE IF NOT EXISTS days (
  day TEXT PRIMARY KEY,    -- the local date, YYYY-MM-DD
  solar_kwh REAL NOT NULL, home_kwh REAL NOT NULL, import_kwh REAL NOT NULL, export_kwh REAL NOT NULL,
  since TEXT,              -- the first reading, when the day is only partly covered
  peak_home_w REAL         -- the highest 5-minute average of home use
);
CREATE TABLE IF NOT EXISTS circuit_days (
  day TEXT NOT NULL,       -- the local date, YYYY-MM-DD
  channel INTEGER NOT NULL,-- the SEM-Meter's clamp, 1 to 16; 0 is the whole home over the same minutes
  name TEXT,
  kwh REAL NOT NULL,
  since TEXT,              -- the meter's first reading, when the day is only partly covered
  PRIMARY KEY (day, channel)
);
"""


def battery_today(series: list[dict], now: datetime) -> dict | None:
    """What the battery did today, from the 5-minute averages: kWh it took in and kWh it gave out, and its lowest
    and highest charge with when ("h": hours since local midnight, the start of those 5 minutes). None until
    there's a battery reading today."""
    flows = [p for p in series if p["battery_w"] is not None]
    socs = [p for p in series if p["soc_pct"] is not None]
    if not flows and not socs:
        return None
    now_h = (now - midnight(now.date(), now.tzinfo)).total_seconds() / 3600
    charged = discharged = 0.0
    for p in flows:  # the newest 5 minutes are still filling up: count only the part that has passed
        kwh = p["battery_w"] * max(0.0, min(BUCKET_S / 3600, now_h - p["h"])) / 1000
        if kwh > 0:
            discharged += kwh
        else:
            charged -= kwh

    def point(p: dict | None) -> dict | None:
        return {"pct": p["soc_pct"], "h": p["h"]} if p else None

    return {"charged_kwh": round(charged, 2), "discharged_kwh": round(discharged, 2),
            "low": point(min(socs, key=lambda p: p["soc_pct"], default=None)),
            "high": point(max(socs, key=lambda p: p["soc_pct"], default=None))}


@dataclass
class CircuitDay:
    """Each circuit's energy today, by clamp, and the whole home's over the minutes the meter was read."""

    kwh: dict[int, float] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)
    home_kwh: float = 0.0
    since: datetime | None = None

    def rows(self, day: date) -> list[tuple]:
        since = self.since.isoformat() if self.since else None
        return [(day.isoformat(), 0, None, self.home_kwh, since)] + [
            (day.isoformat(), n, self.names.get(n), kwh, since) for n, kwh in sorted(self.kwh.items())]

    @classmethod
    def from_rows(cls, rows: list[tuple]) -> CircuitDay | None:
        if not rows:
            return None
        c = cls(since=datetime.fromisoformat(rows[0][4]) if rows[0][4] else None)
        for _, n, name, kwh, _ in rows:
            if n == 0:
                c.home_kwh = kwh
            else:
                c.kwh[n], c.names[n] = kwh, name or f"Circuit {n}"
        return c


@dataclass
class Day:
    day: date
    solar_kwh: float = 0.0
    home_kwh: float = 0.0
    import_kwh: float = 0.0
    export_kwh: float = 0.0
    since: datetime | None = None
    peak_home_w: float | None = None
    circuits: CircuitDay | None = None

    def row(self) -> tuple:
        return (self.day.isoformat(), self.solar_kwh, self.home_kwh, self.import_kwh, self.export_kwh,
                self.since.isoformat() if self.since else None, self.peak_home_w)

    @classmethod
    def from_row(cls, r: tuple) -> Day:
        return cls(date.fromisoformat(r[0]), r[1], r[2], r[3], r[4], datetime.fromisoformat(r[5]) if r[5] else None, r[6])


@dataclass
class _Bucket:
    ts: int
    sums: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)

    def add(self, values: dict[str, float | None]) -> None:
        for k, v in values.items():
            if v is not None:
                self.sums[k] = self.sums.get(k, 0.0) + v
                self.counts[k] = self.counts.get(k, 0) + 1

    def averages(self) -> dict[str, float | None]:
        return {k: self.sums[k] / self.counts[k] if self.counts.get(k) else None for k in FIELDS}


def values(s: Snapshot) -> dict[str, float | None]:
    """The figures kept from one reading. Off-grid, nothing flows to or from the grid."""
    return {"solar_w": s.solar.watts, "home_w": s.home.watts, "grid_w": 0.0 if s.off_grid else s.grid.watts,
            "battery_w": s.battery_w, "soc_pct": s.soc_pct, "sun_wm2": s.weather.sun_wm2 if s.weather else None}


def _trapezoid(a: float | None, b: float | None, hours: float, part: Callable[[float], float] = lambda w: w) -> float:
    return 0.0 if a is None or b is None else (part(a) + part(b)) / 2 * hours / 1000


def midnight(d: date, tz) -> datetime:
    return datetime.combine(d, time(), tzinfo=tz)


class Store:
    def __init__(self, path: Path | None) -> None:
        """path: the SQLite file, or None to keep everything in memory (the demo, and tests)."""
        self.path = path
        self._failed = False
        self._day: Day | None = None
        self._bucket: _Bucket | None = None
        self._last: tuple[datetime, dict[str, float | None]] | None = None
        self._last_circuits: dict[int, float] | None = None
        self._tz = None
        try:
            if path is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(str(path) if path else ":memory:")
            self._db.executescript(SCHEMA)
        except (sqlite3.Error, OSError) as exc:
            self._fail(exc)
            self._db = sqlite3.connect(":memory:")
            self._db.executescript(SCHEMA)

    # --- taking readings in ----------------------------------------------------------------------

    def add(self, s: Snapshot) -> EnergyToday:
        """Add one reading. Returns today's totals so far."""
        t, v = s.time, values(s)
        self._tz = t.tzinfo
        if self._day is None or t.date() != self._day.day:
            self._new_day(t)
        d = self._day
        circuits = {x.channel: max(0.0, x.watts) for x in s.circuits.circuits} if s.circuits else None
        if s.circuits:
            if d.circuits is None:  # the meter's first reading today
                late = (t - midnight(t.date(), t.tzinfo)).total_seconds() > LATE_START_S
                d.circuits = CircuitDay(since=t if late else None)
            d.circuits.names.update({x.channel: x.name for x in s.circuits.circuits})
        if self._last is not None:
            lt, lv = self._last
            secs = (t - lt).total_seconds()
            if 0 < secs <= MAX_GAP_S and lt.date() == t.date():
                h = secs / 3600
                if circuits is not None and self._last_circuits is not None and d.circuits is not None:
                    c, lc = d.circuits, self._last_circuits
                    for n, w in circuits.items():
                        c.kwh[n] = c.kwh.get(n, 0.0) + _trapezoid(lc.get(n), w, h)
                    c.home_kwh += _trapezoid(lv["home_w"], v["home_w"], h, lambda w: max(w, 0.0))
                d.solar_kwh += _trapezoid(lv["solar_w"], v["solar_w"], h, lambda w: max(w, 0.0))
                d.home_kwh += _trapezoid(lv["home_w"], v["home_w"], h, lambda w: max(w, 0.0))
                d.import_kwh += _trapezoid(lv["grid_w"], v["grid_w"], h, lambda w: max(w, 0.0))
                d.export_kwh += _trapezoid(lv["grid_w"], v["grid_w"], h, lambda w: max(-w, 0.0))
        self._last, self._last_circuits = (t, v), circuits
        if s.solar_today_kwh is not None and s.solar_today_since is None:  # a counter that covers the whole day
            d.solar_kwh = s.solar_today_kwh
        if s.franklin is not None and s.franklin.home_today_kwh is not None:  # the aGate's own, via the cloud
            d.home_kwh = s.franklin.home_today_kwh
        ts = int(t.timestamp()) // BUCKET_S * BUCKET_S
        if self._bucket is not None and self._bucket.ts != ts:
            self._close_bucket()
        if self._bucket is None:
            self._bucket = _Bucket(ts)
        self._bucket.add(v)
        return self.today()

    def _new_day(self, t: datetime) -> None:
        if self._bucket is not None:
            self._close_bucket()  # it belongs to the day that's ending
        elif self._day is not None:
            self._write(lambda db: self._save_day(db))
        running = self._day is not None  # across midnight, the new day is covered from its start
        saved = self._read("SELECT * FROM days WHERE day = ?", (t.date().isoformat(),))
        if saved:
            self._day = Day.from_row(saved[0])  # a restart during the day: carry on
            self._day.circuits = CircuitDay.from_rows(self._read(
                "SELECT * FROM circuit_days WHERE day = ? ORDER BY channel", (t.date().isoformat(),)))
        else:
            late = (t - midnight(t.date(), t.tzinfo)).total_seconds() > LATE_START_S
            self._day = Day(t.date(), since=t if late and not running else None)
        cutoff = int((t - timedelta(days=KEEP_DAYS)).timestamp())
        self._write(lambda db: db.execute("DELETE FROM buckets WHERE ts < ?", (cutoff,)))

    def _close_bucket(self) -> None:
        b, d = self._bucket, self._day
        self._bucket = None
        avg = b.averages()
        same_day = d is not None and self._tz is not None and datetime.fromtimestamp(b.ts, self._tz).date() == d.day
        if same_day and avg["home_w"] is not None:
            d.peak_home_w = max(d.peak_home_w or 0.0, avg["home_w"])

        def write(db: sqlite3.Connection) -> None:
            db.execute("INSERT OR REPLACE INTO buckets VALUES (?, ?, ?, ?, ?, ?, ?)", (b.ts, *(avg[k] for k in FIELDS)))
            if d is not None:
                self._save_day(db)
        self._write(write)

    def _save_day(self, db: sqlite3.Connection) -> None:
        db.execute("INSERT OR REPLACE INTO days VALUES (?, ?, ?, ?, ?, ?, ?)", self._day.row())
        if self._day.circuits is not None:
            db.executemany("INSERT OR REPLACE INTO circuit_days VALUES (?, ?, ?, ?, ?)",
                           self._day.circuits.rows(self._day.day))

    def close(self) -> None:
        """Write everything still in memory: call when stopping."""
        if self._bucket is not None:
            self._close_bucket()
        elif self._day is not None:
            self._write(lambda db: self._save_day(db))

    def _write(self, fn: Callable[[sqlite3.Connection], object]) -> None:
        try:
            with self._db:
                fn(self._db)
        except sqlite3.Error as exc:
            self._fail(exc)

    def _read(self, sql: str, args: Iterable = ()) -> list[tuple]:
        try:
            return self._db.execute(sql, tuple(args)).fetchall()
        except sqlite3.Error as exc:
            self._fail(exc)
            return []

    def _fail(self, exc: Exception) -> None:
        if not self._failed:
            log.error("Can't save the energy history (%s): keeping it in memory until the app restarts", exc)
        self._failed = True

    # --- the demo's made-up history ------------------------------------------------------------------

    def prefill(self, days: Iterable[Day], buckets: Iterable[tuple[int, dict[str, float | None]]]) -> None:
        days = list(days)

        def write(db: sqlite3.Connection) -> None:
            db.executemany("INSERT OR REPLACE INTO days VALUES (?, ?, ?, ?, ?, ?, ?)", [d.row() for d in days])
            db.executemany("INSERT OR REPLACE INTO circuit_days VALUES (?, ?, ?, ?, ?)",
                           [r for d in days if d.circuits for r in d.circuits.rows(d.day)])
            db.executemany("INSERT OR REPLACE INTO buckets VALUES (?, ?, ?, ?, ?, ?, ?)",
                           [(ts, *(v.get(k) for k in FIELDS)) for ts, v in buckets])
        self._write(write)

    # --- what the page shows ---------------------------------------------------------------------------

    def today(self) -> EnergyToday | None:
        d = self._day
        if d is None:
            return None
        c = d.circuits
        circuits = CircuitsToday({n: round(k, 3) for n, k in c.kwh.items()}, round(c.home_kwh, 3), c.since,
                                 dict(c.names)) if c else None
        return EnergyToday(round(d.solar_kwh, 3), round(d.home_kwh, 3), round(d.import_kwh, 3), round(d.export_kwh, 3),
                           since=d.since, peak_home_w=d.peak_home_w, circuits=circuits)

    def days(self, first: date, last: date) -> dict[date, Day]:
        out = {Day.from_row(r).day: Day.from_row(r) for r in self._read(
            "SELECT * FROM days WHERE day BETWEEN ? AND ? ORDER BY day", (first.isoformat(), last.isoformat()))}
        if self._day is not None and first <= self._day.day <= last:
            out[self._day.day] = self._day  # today, as it stands
        return out

    def series(self, now: datetime) -> list[dict]:
        """Today's 5-minute averages, oldest first, with "h": hours since local midnight."""
        start = midnight(now.date(), now.tzinfo)
        end = midnight(now.date() + timedelta(days=1), now.tzinfo)
        rows = {r[0]: dict(zip(FIELDS, r[1:])) for r in self._read(
            "SELECT * FROM buckets WHERE ts >= ? AND ts < ? ORDER BY ts", (int(start.timestamp()), int(end.timestamp())))}
        if self._bucket is not None and start.timestamp() <= self._bucket.ts < end.timestamp():
            rows[self._bucket.ts] = self._bucket.averages()
        return [{"h": round((datetime.fromtimestamp(ts, now.tzinfo) - start).total_seconds() / 3600, 4),
                 **{k: None if v is None else round(v, 1) for k, v in row.items()}} for ts, row in sorted(rows.items())]

    def history(self, now: datetime) -> dict:
        """Everything the page's charts and totals need, for the day `now` falls in."""
        today = now.date()
        starts = {"today": today, "week": today - timedelta(days=today.weekday()), "month": today.replace(day=1),
                  "year": today.replace(month=1, day=1)}
        year = self.days(starts["year"], today)
        oldest = self._read("SELECT MIN(day) FROM days")
        first_day = min([today]
                        + ([date.fromisoformat(oldest[0][0])] if oldest and oldest[0][0] else [])
                        + ([self._day.day] if self._day is not None else []))
        totals = []
        for name in PERIODS:
            ds = [d for day, d in year.items() if day >= starts[name]]
            since = None
            if name == "today":
                since = self._day.since.isoformat() if self._day is not None and self._day.since else None
            elif first_day > starts[name]:
                since = first_day.isoformat()
            totals.append({"period": name, "start": starts[name].isoformat(), "end": today.isoformat(), "since": since,
                           **{k: round(sum(getattr(d, k) for d in ds), 2)
                              for k in ("solar_kwh", "home_kwh", "import_kwh", "export_kwh")}})
        week = self.days(today - timedelta(days=6), today)
        last7 = []
        for i in range(6, -1, -1):
            day = today - timedelta(days=i)
            d = week.get(day)
            last7.append({"day": day.isoformat(), **({k: round(getattr(d, k), 2) for k in
                                                      ("solar_kwh", "home_kwh", "import_kwh", "export_kwh")} if d else
                                                     dict.fromkeys(("solar_kwh", "home_kwh", "import_kwh", "export_kwh")))})
        series = self.series(now)
        return {"day": today.isoformat(), "series": series, "week": last7, "totals": totals,
                "first_day": first_day.isoformat(), "battery": battery_today(series, now)}
