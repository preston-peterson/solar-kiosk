from helpers import NOON, enphase, franklin

from solar_kiosk import combine
from solar_kiosk.models import Value


class TestSolar:
    def test_production_ct_wins(self):
        assert combine.solar(enphase(solar=5000), franklin(solar_w=4900)) == Value(5000)

    def test_agate_beats_inverter_reports(self):
        assert combine.solar(enphase(inverters=True), franklin(solar_w=4900)) == Value(4900, "measured by aGate")

    def test_agate_reading_zero_while_inverters_produce_is_ignored(self):
        # the PV isn't wired through the aGate
        got = combine.solar(enphase(solar=3000, inverters=True), franklin(solar_w=0))
        assert got == Value(3000, "inverter report, updates every few min")

    def test_agate_zero_at_night_is_used(self):
        assert combine.solar(enphase(solar=0, inverters=True), franklin(solar_w=0)) == Value(0, "measured by aGate")

    def test_agate_only_is_clamped_at_zero(self):
        assert combine.solar(None, franklin(solar_w=-20)) == Value(0, "measured by aGate")

    def test_inverters_when_agate_has_no_solar(self):
        assert combine.solar(enphase(solar=2500, inverters=True), franklin(solar_w=None)).watts == 2500

    def test_nothing(self):
        assert combine.solar(None, None) == Value(None)


class TestHome:
    def test_agate_measurement_wins(self):
        assert combine.home(enphase(consumption=9999), franklin(home_w=1400)) == Value(1400, "measured by aGate")

    def test_enphase_load_corrected_for_discharge(self):
        # battery discharging 2 kW: the consumption CT only sees the 0.5 kW the battery didn't cover
        got = combine.home(enphase(consumption=500), franklin(home_w=None, battery_w=2000))
        assert got == Value(2500, "Enphase load + battery")

    def test_enphase_load_corrected_for_charge(self):
        got = combine.home(enphase(consumption=4000), franklin(home_w=None, battery_w=-3000))
        assert got.watts == 1000

    def test_enphase_only_includes_battery_charging(self):
        assert combine.home(enphase(consumption=4000), None) == Value(4000, "Enphase load (includes battery charging)")

    def test_nothing_without_consumption_cts_or_agate(self):
        assert combine.home(enphase(consumption=None), None) == Value(None)


class TestGrid:
    def test_enphase_ct_wins(self):
        assert combine.grid(enphase(grid=-3500), franklin(grid_w=-3400)) == Value(-3500)

    def test_agate_without_consumption_cts(self):
        assert combine.grid(enphase(grid=None), franklin(grid_w=800)) == Value(800, "measured by aGate")

    def test_nothing(self):
        assert combine.grid(None, None) == Value(None)


class TestSolarToday:
    def test_full_day_counter_wins(self):
        assert combine.solar_today(18.2, None, franklin(solar_today_kwh=17.9)) == (18.2, None)

    def test_partial_counter_uses_agate_total(self):
        assert combine.solar_today(3.1, NOON, franklin(solar_today_kwh=17.9)) == (17.9, None)

    def test_partial_counter_without_agate(self):
        assert combine.solar_today(3.1, NOON, None) == (3.1, NOON)

    def test_agate_only(self):
        assert combine.solar_today(None, None, franklin(solar_today_kwh=17.9)) == (17.9, None)


class TestReconcile:
    """solar + grid + battery should equal home; when one meter is out of step, the others win."""

    def go(self, solar=2100.0, grid=6900.0, home=9000.0, battery=6800.0, agate_grid=6900.0, grid_note=""):
        f = franklin(battery_w=battery, home_w=home, grid_w=agate_grid, solar_w=solar)
        return combine.reconcile(Value(solar), Value(grid, grid_note), Value(home), battery, f)

    def test_figures_that_add_up_are_left_alone(self):
        assert self.go(battery=0.0) == (Value(6900.0), 0.0, None)
        assert self.go(grid=100.0, agate_grid=100.0) == (Value(100.0), 6800.0, None)

    def test_small_differences_are_left_alone(self):
        assert self.go(battery=400.0, agate_grid=6500.0) == (Value(6900.0), 400.0, None)

    def test_battery_out_of_step_with_both_grid_meters_is_shown_idle(self):
        # seen in the field: importing 6.9 kW, "powering the home 6.8 kW", home 9.0 kW, battery stayed at 99%
        assert self.go() == (Value(6900.0), 0.0, "showed the battery as idle")

    def test_enphase_grid_out_of_step_uses_the_agates(self):
        # the aGate saw the battery covering the home with almost nothing from the grid
        assert self.go(agate_grid=100.0) == (Value(100.0, "measured by aGate"), 6800.0, "used the aGate's grid figure")

    def test_charging_out_of_step_is_shown_idle(self):
        assert self.go(grid=-2000.0, home=1000.0, solar=3000.0, battery=-3000.0, agate_grid=-2000.0)[1:] == (
            0.0, "showed the battery as idle")

    def test_nothing_adds_up_leaves_everything(self):
        assert self.go(agate_grid=4000.0, battery=1000.0) == (Value(6900.0), 1000.0, None)

    def test_missing_figures_leave_everything(self):
        f = franklin(battery_w=6800.0)
        assert combine.reconcile(Value(None), Value(6900.0), Value(9000.0), 6800.0, f) == (Value(6900.0), 6800.0, None)
        assert combine.reconcile(Value(2100.0), Value(6900.0), Value(9000.0), None, f) == (Value(6900.0), None, None)
        assert combine.reconcile(Value(2100.0), Value(6900.0), Value(9000.0), 6800.0, None)[1] == 6800.0

    def test_grid_already_from_the_agate_is_not_swapped(self):
        assert self.go(agate_grid=100.0, grid_note="measured by aGate")[1:] == (6800.0, None)
