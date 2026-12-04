"""The energy history: today's totals, the 5-minute averages, daily totals and what the page gets. Invented values."""

from datetime import date, datetime, timedelta

import pytest
from helpers import NOON, TZ, franklin

from solar_kiosk import combine
from solar_kiosk.models import Snapshot, Value, WeatherReading
from solar_kiosk.store import BUCKET_S, Day, Store, battery_today


def snap(t, solar=3000.0, home=1000.0, grid=-2000.0, *, soc=60.0, battery=0.0, off_grid=False, counter=None,
         counter_since=None, f=None, sun=None):
    weather = WeatherReading(t, None, None, None, None, None, None, None, None, sun, 0.0, False) if sun is not None else None
    return Snapshot(time=t, solar=Value(solar), home=Value(home), grid=Value(grid), battery_w=battery, soc_pct=soc,
                    off_grid=off_grid, solar_today_kwh=counter, solar_today_since=counter_since, solar_peak_w=None,
                    solar_peak_time=None, enphase=None, enphase_error=None, franklin=f, franklin_error=None,
                    franklin_updated=None, weather=weather)


def feed(store, start, minutes, every_s=15, **kw):
    t, end, today = start, start + timedelta(minutes=minutes), None
    while t <= end:
        today = store.add(snap(t, **kw))
        t += timedelta(seconds=every_s)
    return today, t - timedelta(seconds=every_s)


START = NOON.replace(hour=0, minute=1)


def test_an_hour_of_steady_power_adds_up():
    today, _ = feed(Store(None), START, 60, solar=3000, home=1000, grid=-2000)
    assert (today.solar_kwh, today.home_kwh, today.import_kwh, today.export_kwh) == pytest.approx((3, 1, 0, 2), abs=1e-6)
    assert today.since is None  # started within minutes of midnight: the whole day is covered


def test_importing_and_exporting_are_kept_apart():
    s = Store(None)
    feed(s, START, 30, grid=1200)
    today, _ = feed(s, START + timedelta(minutes=30, seconds=15), 30, grid=-600)
    assert today.import_kwh == pytest.approx(0.6, abs=0.01) and today.export_kwh == pytest.approx(0.3, abs=0.01)


def test_a_gap_is_left_out_not_guessed():
    s = Store(None)
    feed(s, START, 60, home=1000)
    today, _ = feed(s, START + timedelta(hours=3), 60, home=1000)  # the Pi was off for two hours
    assert today.home_kwh == pytest.approx(2.0, abs=1e-6)


def test_a_late_start_marks_today_as_partial():
    today, _ = feed(Store(None), NOON.replace(hour=9, minute=30), 10)
    assert today.since == NOON.replace(hour=9, minute=30)


def test_a_full_day_counter_wins_for_solar():
    s = Store(None)
    today, _ = feed(s, NOON.replace(hour=9), 10, counter=12.5)
    assert today.solar_kwh == 12.5
    today, _ = feed(s, NOON.replace(hour=9, minute=11), 1, counter=3.0, counter_since=NOON.replace(hour=9))
    assert today.solar_kwh > 12.5  # a partial counter doesn't replace what's been added up


def test_the_agate_cloud_daily_home_total_wins():
    today, _ = feed(Store(None), START, 5, f=franklin(home_today_kwh=7.25))
    assert today.home_kwh == 7.25


def test_off_grid_nothing_flows_to_the_grid():
    today, _ = feed(Store(None), START, 30, grid=900, off_grid=True)
    assert today.import_kwh == 0 and today.export_kwh == 0


def test_five_minute_averages_and_the_peak(tmp_path):
    s = Store(tmp_path / "h.sqlite")
    feed(s, START, 4, home=1000)  # 00:01 to 00:05 crosses one 5-minute boundary
    t = START.replace(minute=5, second=15)
    feed(s, t, 3, home=3000)
    rows = s.series(NOON)
    assert [r["h"] for r in rows] == pytest.approx([0.0, 5 / 60], abs=1e-3)
    assert rows[0]["home_w"] == pytest.approx(1000) and rows[1]["home_w"] == pytest.approx(3000, abs=200)
    assert s.today().peak_home_w == pytest.approx(1000)  # only finished 5-minute blocks count
    s.close()
    assert Store(tmp_path / "h.sqlite").series(NOON)[1]["home_w"] == pytest.approx(3000, abs=200)


def test_writes_once_per_five_minutes(tmp_path, monkeypatch):
    s = Store(tmp_path / "h.sqlite")
    writes = []
    real = s._write
    monkeypatch.setattr(s, "_write", lambda fn: (writes.append(1), real(fn)))
    feed(s, START.replace(minute=0, second=10), 60, every_s=15)  # 240 readings
    assert 11 <= len(writes) <= 13


def test_a_restart_carries_on_today(tmp_path):
    path = tmp_path / "h.sqlite"
    s = Store(path)
    _, last = feed(s, START, 60, home=1000)
    s.close()
    again = Store(path)
    today, _ = feed(again, last + timedelta(minutes=2), 60, home=1000)
    assert today.home_kwh == pytest.approx(2.0, abs=1e-6) and today.since is None


def test_midnight_starts_a_new_day_and_keeps_yesterday(tmp_path):
    s = Store(tmp_path / "h.sqlite")
    feed(s, NOON.replace(hour=23, minute=0), 59, home=2000)
    today, _ = feed(s, NOON.replace(hour=0, minute=0) + timedelta(days=1), 30, home=1000)
    assert today.home_kwh == pytest.approx(0.5, abs=1e-6) and today.since is None  # running across midnight
    yesterday = s.days(NOON.date(), NOON.date())[NOON.date()]
    assert yesterday.home_kwh == pytest.approx(2 * 59 / 60, abs=0.01)


def test_a_disk_that_fails_is_logged_once_and_the_page_keeps_working(tmp_path, caplog):
    s = Store(tmp_path / "h.sqlite")
    s._db.close()  # as if the card went away
    today, _ = feed(s, START, 30)
    assert today.home_kwh == pytest.approx(0.5, abs=1e-6)
    assert sum("Can't save the energy history" in r.message for r in caplog.records) == 1


def test_history_for_the_page():
    s = Store(None)
    s.prefill([Day(NOON.date() - timedelta(days=i), 30.0, 20.0, 2.0, 12.0) for i in range(1, 200)], [])
    feed(s, START, 60)
    h = s.history(NOON)
    by = {p["period"]: p for p in h["totals"]}
    assert by["today"]["solar_kwh"] == pytest.approx(3) and by["today"]["since"] is None
    # Friday 12 June 2026: the week started Monday the 8th, so four earlier days plus today
    assert by["week"]["start"] == "2026-06-08" and by["week"]["solar_kwh"] == pytest.approx(4 * 30 + 3)
    assert by["month"]["solar_kwh"] == pytest.approx(11 * 30 + 3)
    assert by["year"]["start"] == "2026-01-01" and by["year"]["since"] is None
    assert [d["day"] for d in h["week"]][-1] == "2026-06-12" and len(h["week"]) == 7
    assert h["week"][0]["solar_kwh"] == 30.0 and h["series"]


def test_what_the_battery_did_today():
    h = lambda hh: {"h": hh, "battery_w": None, "soc_pct": None}
    series = [{**h(1.0), "battery_w": 1200.0, "soc_pct": 40.0},  # powering the home: 1.2 kW for 5 minutes
              {**h(9.0), "battery_w": -3000.0, "soc_pct": 35.0},  # charging
              {**h(11.0), "battery_w": -3000.0, "soc_pct": 90.0},
              {**h(11.95), "battery_w": -6000.0, "soc_pct": 90.0},  # still filling: 1 of its 5 minutes has passed
              h(11.9)]
    b = battery_today(series, NOON.replace(hour=11, minute=58))
    assert b["discharged_kwh"] == pytest.approx(0.1) and b["charged_kwh"] == pytest.approx(0.25 + 0.25 + 0.1, abs=.01)
    assert b["low"] == {"pct": 35.0, "h": 9.0} and b["high"] == {"pct": 90.0, "h": 11.0}  # the first time it got there
    assert battery_today([h(1.0)], NOON) is None  # no battery


def test_a_new_install_says_since_when():
    s = Store(None)
    s.prefill([Day(date(2026, 6, 10), 30.0, 20.0, 2.0, 12.0)], [])
    feed(s, NOON.replace(hour=9), 5)
    by = {p["period"]: p for p in s.history(NOON)["totals"]}
    assert by["today"]["since"] == NOON.replace(hour=9).isoformat()
    assert by["week"]["since"] == by["year"]["since"] == "2026-06-10"
    assert [d["solar_kwh"] for d in s.history(NOON)["week"]][:4] == [None] * 4  # no data, not zero


def test_sunlight_is_kept_for_later():
    s = Store(None)
    feed(s, START, 10, sun=640.0)
    assert s.series(NOON)[0]["sun_wm2"] == pytest.approx(640)


def test_bucket_times_are_whole_five_minutes():
    s = Store(None)
    feed(s, datetime(2026, 6, 12, 0, 3, 7, tzinfo=TZ), 1)
    assert s._bucket.ts % BUCKET_S == 0


def test_backup_estimate():
    b = combine.backup(55.0, 30000, 1000, 2000, None, 0)
    assert b["usable_kwh"] == pytest.approx(15) and b["hours"] == [15.0, 7.5, None, None]
    assert combine.backup(55.0, None, 1000) is None and combine.backup(None, 30000, 1000) is None
    assert combine.backup(3.0, 30000, 1000)["hours"] == [0.0]  # below the floor: nothing to give


# --- a SEM-Meter's circuits ----------------------------------------------------------------------------------

from dataclasses import replace  # noqa: E402

from solar_kiosk.models import Circuit, CircuitsReading  # noqa: E402


def circ_snap(t, *watts, home=1000.0):
    c = CircuitsReading(t, "EXAMPLE01", tuple(Circuit(i + 1, f"Example {i + 1}", w) for i, w in enumerate(watts)))
    return replace(snap(t, home=home), circuits=c)


def test_each_circuit_adds_up_with_the_home_over_the_same_minutes():
    store, t = Store(None), START
    store.add(snap(t))  # before the meter: counts for the home, not for the circuits
    t += timedelta(minutes=5)
    for _ in range(241):  # an hour, every 15 s
        today = store.add(circ_snap(t, 400.0, 200.0, -50.0))
        t += timedelta(seconds=15)
    c = today.circuits
    assert c.kwh == {1: pytest.approx(0.4), 2: pytest.approx(0.2), 3: 0.0}  # a negative reading counts as nothing
    assert c.home_kwh == pytest.approx(1.0) and today.home_kwh == pytest.approx(1 + 5 / 60, abs=.001)
    assert c.since is None and c.names[1] == "Example 1"


def test_circuits_set_up_during_the_day_are_marked_partial_and_survive_a_restart(tmp_path):
    path, t = tmp_path / "history.sqlite", NOON
    store = Store(path)
    for _ in range(41):
        store.add(circ_snap(t, 600.0))
        t += timedelta(seconds=15)
    store.close()
    again = Store(path)
    today = again.add(circ_snap(t, 600.0))
    assert today.circuits.since == NOON and today.circuits.kwh[1] == pytest.approx(0.1)
    assert today.circuits.names == {1: "Example 1"}


def test_no_meter_no_circuits():
    store = Store(None)
    assert store.add(snap(START)).circuits is None
