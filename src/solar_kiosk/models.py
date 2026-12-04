"""Readings from each source, and the combined snapshot the screen shows.

Power is in watts throughout, with these signs:
  grid     + importing from the grid, − exporting to it
  battery  + discharging (powering the home), − charging
Solar and home use are never negative.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class EnphaseReading:
    """One poll of the Enphase IQ Gateway.

    solar_w comes from the production CT when one is installed (real time); otherwise from the
    microinverter reports, which update only every few minutes (solar_from_inverters=True).
    consumption_w is the total-consumption CT. A FranklinWH aGate sits downstream of it, so battery
    charging adds to it and discharging subtracts from it. It is None without consumption CTs.
    grid_w is the net-consumption CT (+ import / − export), None without consumption CTs.
    """

    time: datetime
    solar_w: float
    consumption_w: float | None
    grid_w: float | None
    solar_lifetime_wh: float
    solar_from_inverters: bool = False
    panels_w: dict[str, float] = field(default_factory=dict)  # microinverter serial → last report


@dataclass(frozen=True)
class FranklinReading:
    """One poll of the FranklinWH aGate. A None field means this source doesn't provide it."""

    soc_pct: float | None
    battery_w: float | None
    home_w: float | None
    grid_w: float | None
    solar_w: float | None = None  # 0 when the PV isn't wired through the aGate
    home_today_kwh: float | None = None  # the aGate's own daily totals, reset at local midnight
    solar_today_kwh: float | None = None
    off_grid: bool | None = None
    capacity_wh: float | None = None  # the battery's size, when the source says


@dataclass(frozen=True)
class WeatherReading:
    """The latest WeatherFlow Tempest observation, in metric units."""

    time: datetime
    temp_c: float | None
    humidity_pct: float | None
    pressure_mb: float | None
    wind_ms: float | None  # from the 3-second rapid wind when it's fresh, else the 1-minute average
    wind_gust_ms: float | None
    wind_dir_deg: float | None
    uv: float | None
    illuminance_lux: float | None
    sun_wm2: float | None  # solar radiation on a flat surface
    rain_today_mm: float
    raining: bool
    last_strike_km: float | None = None
    last_strike_time: datetime | None = None
    strikes_last_hour: int = 0


@dataclass(frozen=True)
class Circuit:
    """One clamp of a SEM-Meter: the circuit it's on, and its power in watts (multiplier applied)."""

    channel: int  # the clamp's number on the meter, 1 to 16
    name: str
    watts: float


@dataclass(frozen=True)
class CircuitsReading:
    """The latest message from a Fusion Energy SEM-Meter, which measures the breaker panel's circuits."""

    time: datetime
    meter: str  # its serial number
    circuits: tuple[Circuit, ...]


@dataclass(frozen=True)
class CircuitsToday:
    """Each circuit's energy today, and the whole home's over the same minutes, so the two can be compared."""

    kwh: dict[int, float]  # by clamp number
    home_kwh: float
    since: datetime | None = None  # set when these cover only part of today
    names: dict[int, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Value:
    """A combined figure and where it came from ("" = the preferred source)."""

    watts: float | None
    source: str = ""


@dataclass(frozen=True)
class EnergyToday:
    """Today's energy so far, in kWh, added up from the readings (see store.py)."""

    solar_kwh: float
    home_kwh: float
    import_kwh: float
    export_kwh: float
    since: datetime | None = None  # set when these cover only part of today
    peak_home_w: float | None = None  # the highest 5-minute average of home use today
    circuits: CircuitsToday | None = None  # with a SEM-Meter


@dataclass(frozen=True)
class Snapshot:
    """Everything known at one poll: each source's reading or error, plus the combined figures."""

    time: datetime
    solar: Value
    home: Value
    grid: Value
    battery_w: float | None
    soc_pct: float | None
    off_grid: bool | None
    solar_today_kwh: float | None
    solar_today_since: datetime | None  # set when today's total covers only part of the day
    solar_peak_w: float | None
    solar_peak_time: datetime | None
    enphase: EnphaseReading | None
    enphase_error: str | None
    franklin: FranklinReading | None
    franklin_error: str | None
    franklin_updated: datetime | None
    weather: WeatherReading | None
    today: EnergyToday | None = None
    circuits: CircuitsReading | None = None
    circuits_error: str | None = None
