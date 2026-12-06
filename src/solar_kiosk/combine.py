"""Rules for merging the Enphase and FranklinWH readings into one set of figures.

The behavior follows FrankEnPoller (GPL-3.0, github.com/GasBandit/FrankEnPoller), re-implemented here.
"""

from __future__ import annotations

from datetime import datetime

from .models import EnphaseReading, FranklinReading, Value

# Below this the aGate's solar reading counts as idle; above this the inverters count as producing.
# Both at once means the PV isn't wired through the aGate, so its solar reading is ignored.
AGATE_SOLAR_IDLE_W = 10
INVERTER_SOLAR_ACTIVE_W = 100


def solar(enphase: EnphaseReading | None, franklin: FranklinReading | None) -> Value:
    """Solar power now.

    Prefers the Enphase production CT (real time). Without one, the aGate's reading (every 30 s)
    beats the microinverter reports (every few minutes), unless the aGate reads about zero while
    the inverters are producing.
    """
    if enphase is not None and not enphase.solar_from_inverters:
        return Value(enphase.solar_w)
    if franklin is not None and franklin.solar_w is not None:
        pv_not_through_agate = (
            franklin.solar_w < AGATE_SOLAR_IDLE_W
            and enphase is not None
            and enphase.solar_w > INVERTER_SOLAR_ACTIVE_W
        )
        if not pv_not_through_agate:
            return Value(max(0.0, franklin.solar_w), "measured by aGate")
    if enphase is not None:
        return Value(enphase.solar_w, "inverter report, updates every few min")
    return Value(None)


def home(enphase: EnphaseReading | None, franklin: FranklinReading | None) -> Value:
    """What the house itself is using.

    Prefers the aGate's own measurement; otherwise corrects the Enphase consumption figure
    for battery charge and discharge.
    """
    if franklin is not None and franklin.home_w is not None:
        return Value(franklin.home_w, "measured by aGate")
    if enphase is not None and enphase.consumption_w is not None:
        if franklin is not None and franklin.battery_w is not None:
            return Value(enphase.consumption_w + franklin.battery_w, "Enphase load + battery")
        return Value(enphase.consumption_w, "Enphase load (includes battery charging)")
    return Value(None)


def grid(enphase: EnphaseReading | None, franklin: FranklinReading | None) -> Value:
    """Grid power, + import / − export. Prefers the Enphase consumption CTs, else the aGate."""
    if enphase is not None and enphase.grid_w is not None:
        return Value(enphase.grid_w)
    if franklin is not None and franklin.grid_w is not None:
        return Value(franklin.grid_w, "measured by aGate")
    return Value(None)


OUT_OF_STEP_W = 500  # how far solar + grid + battery may be from the home figure before one meter is out of step


def reconcile(solar: Value, grid: Value, home: Value, battery_w: float | None,
              franklin: FranklinReading | None) -> tuple[Value, float | None, str | None]:
    """Make the figures add up (solar + grid + battery = home) when one meter is out of step with the others.

    For an aGate read at the same moment as the Enphase gateway (over Modbus). Seen in the field: grid importing
    6.9 kW, battery "powering the home" 6.8 kW, home 9.0 kW, while the battery stayed at 99%. Two fixes, tried in turn:
    1. The aGate's own grid meter makes the figures add up: the Enphase grid figure is the odd one out, so use the
       aGate's (both its figures are from the same moment).
    2. Solar + grid already cover the home, and the aGate's grid meter agrees with Enphase's: the battery figure is
       the odd one out, so show the battery as idle.
    Returns the grid, the battery, and what was changed (for the log), or None when nothing was.
    """
    s, g, h = solar.watts, grid.watts, home.watts
    if franklin is None or s is None or g is None or h is None or battery_w is None:
        return grid, battery_w, None
    tolerance = max(OUT_OF_STEP_W, 0.1 * abs(h))

    def adds_up(grid_w: float, bat_w: float) -> bool:
        return abs(s + grid_w + bat_w - h) <= tolerance

    if adds_up(g, battery_w):
        return grid, battery_w, None
    agate_grid = franklin.grid_w
    if agate_grid is not None and grid.source == "" and adds_up(agate_grid, battery_w):
        return Value(agate_grid, "measured by aGate"), battery_w, "used the aGate's grid figure"
    if abs(battery_w) > tolerance and adds_up(g, 0.0) and (agate_grid is None or abs(agate_grid - g) <= tolerance):
        return grid, 0.0, "showed the battery as idle"
    return grid, battery_w, None


BACKUP_FLOOR_PCT = 5  # in an outage, assume the battery runs down to about this, not to empty


def backup(soc_pct: float | None, capacity_wh: float | None, *loads_w: float | None) -> dict | None:
    """How long the battery would keep the home going if the grid went down now, assuming no solar: hours at
    each load given (current use, today's average, today's peak). None when the battery's size isn't known."""
    if soc_pct is None or not capacity_wh:
        return None
    usable_wh = max(0.0, soc_pct - BACKUP_FLOOR_PCT) / 100 * capacity_wh
    return {"usable_kwh": round(usable_wh / 1000, 2), "floor_pct": BACKUP_FLOOR_PCT,
            "hours": [round(usable_wh / w, 2) if w and w > 0 else None for w in loads_w]}


def solar_today(
    counter_kwh: float | None,
    counter_since: datetime | None,
    franklin: FranklinReading | None,
) -> tuple[float | None, datetime | None]:
    """Today's solar energy, best source first.

    1. The Enphase lifetime counter minus a pre-dawn baseline (exact, needs no cloud).
    2. The aGate's own daily solar total, when the counter only covers part of today.
    3. The counter's partial total, shown as "since <time>".
    """
    if counter_kwh is not None and counter_since is None:
        return counter_kwh, None
    if franklin is not None and franklin.solar_today_kwh is not None:
        return franklin.solar_today_kwh, None
    return counter_kwh, counter_since
