"""The SEM-Meter: its MQTT messages, the circuit names Home Assistant keeps on the broker, the listener and the
settings page's test. The serials, names and numbers are invented."""

import asyncio
import json
from datetime import timedelta

import aiomqtt
import pytest
from helpers import ManualClock

from solar_kiosk import checks
from solar_kiosk.sources.semmeter import Listener, MeterState, describe

SERIAL = "EXAMPLE01"


def sense(*watts, mains=3):
    """A meter message: these watts on clamps 1, 2, …, the rest 0, then the mains."""
    w = list(watts) + [0] * (16 - len(watts))
    return json.dumps({"sense": [[1210, 100, round(x * 100), 5000, 0] for x in w] + [[1205, 900, -90000, 9, 9]] * mains})


def named(clamp, name, mult=1, serial=SERIAL):
    return (f"homeassistant/sensor/{serial}_channel_{clamp}_power/config", json.dumps({
        "name": f"{name} Power", "unique_id": f"SEM{serial}_channel_{clamp}_power", "state_topic": f"SEMMETER/{serial}/HA",
        "value_template": f"{{{{value_json.sense[{clamp - 1}][2] | float | multiply(0.01*{mult}.0)}}}}"}))


def test_circuits_named_by_home_assistant_with_their_multipliers():
    m = MeterState(clock=ManualClock())
    m.handle(*named(1, "Range", 2))
    m.handle(*named(2, "Den"))
    m.handle("homeassistant/sensor/example_lamp_power/config", json.dumps({"name": "Lamp Power"}))  # not the meter's
    m.handle(f"SEMMETER/{SERIAL}/HA", sense(600, 45.5, 300))
    r = m.reading()
    assert r.meter == SERIAL
    assert [(c.channel, c.name, c.watts) for c in r.circuits] == [(1, "Range", 1200.0), (2, "Den", 45.5)]


def test_without_names_every_clamp_is_counted_once():
    m = MeterState(clock=ManualClock())
    m.handle(f"SEMMETER/{SERIAL}/HA", sense(600, 45.5))
    r = m.reading()
    assert len(r.circuits) == 16 and r.circuits[0].name == "Circuit 1" and r.circuits[0].watts == 600.0
    assert r.circuits[15].name == "Circuit 16"  # the mains entries after it are left out


def test_a_removed_sensor_drops_its_circuit():
    m = MeterState(clock=ManualClock())
    m.handle(*named(1, "Range"))
    m.handle(*named(2, "Den"))
    m.handle(named(2, "Den")[0], b"")
    m.handle(f"SEMMETER/{SERIAL}/HA", sense(600, 45))
    assert [c.name for c in m.reading().circuits] == ["Range"]


@pytest.mark.parametrize("topic, payload", [
    (f"SEMMETER/{SERIAL}/HA", b"not json"),
    (f"SEMMETER/{SERIAL}/HA", b'{"sense": "nope"}'),
    (f"SEMMETER/{SERIAL}/HA", b"[1, 2]"),
    (f"homeassistant/sensor/{SERIAL}_channel_3_power/config", b"{oops"),
    (f"homeassistant/sensor/{SERIAL}_channel_40_power/config", named(1, "Too far")[1]),
])
def test_bad_messages_are_ignored(topic, payload):
    m = MeterState(clock=ManualClock())
    m.handle(topic, payload)
    assert m.reading() is None and m.names(SERIAL) == {}


def test_a_short_entry_is_skipped():
    m = MeterState(clock=ManualClock())
    m.handle(*named(1, "Range"))
    m.handle(*named(2, "Den"))
    m.handle(f"SEMMETER/{SERIAL}/HA", json.dumps({"sense": [[1210, 100, 5000, 1, 0], [1210]]}))
    assert [c.name for c in m.reading().circuits] == ["Range"]


def test_old_readings_and_problems():
    clock = ManualClock()
    m = MeterState(clock=clock)
    assert m.problem() is None  # still starting
    m.connected()
    clock.tick(seconds=31)
    assert "isn't sending" in m.problem()
    m.handle(f"SEMMETER/{SERIAL}/HA", sense(100))
    assert m.reading() is not None and m.problem() is None
    clock.tick(seconds=61)
    assert m.reading() is None
    m.failed("No answer from example-broker.")
    assert m.problem() == "No answer from example-broker."


def test_the_saved_meter_is_used_when_the_broker_has_two():
    clock = ManualClock()
    m = MeterState("EXAMPLE02", clock=clock)
    m.handle(f"SEMMETER/{SERIAL}/HA", sense(100))
    assert m.reading() is None
    m.connected()
    clock.tick(seconds=31)
    m.handle(f"SEMMETER/{SERIAL}/HA", sense(100))
    assert "not from EXAMPLE02" in m.problem()
    m.handle("SEMMETER/EXAMPLE02/HA", sense(250))
    assert m.reading().meter == "EXAMPLE02" and m.reading().circuits[0].watts == 250.0
    assert MeterState(clock=clock).meters() == []


def test_problems_in_plain_words():
    assert describe(aiomqtt.MqttCodeError(5), "example-broker", 1883) == (
        "The broker didn't accept that username and password.", "login")
    assert describe(aiomqtt.MqttError("[Errno 111] Connection refused"), "example-broker", 1883)[1] == "broker"
    assert describe(aiomqtt.MqttError("[Errno -2] Name or service not known"), "example-broker", 1883) == (
        "Couldn't find example-broker on the home network.", "address")
    assert describe(aiomqtt.MqttError("timed out"), "example-broker", 1883)[1] == "address"


# --- a stand-in broker ---------------------------------------------------------------------------------------

class Msg:
    def __init__(self, topic, payload):
        self.topic, self.payload = topic, payload


class FakeBroker:
    """Hands each client the retained names, then the meter's messages; logins other than the right one fail."""

    def __init__(self, messages, password="example-kiosk-pw", drop_after=None):
        self.messages, self.password, self.drop_after = messages, password, drop_after
        self.connects, self.subscribed, self.published = 0, [], []

    def client(self, host, port, username, password):
        broker = self

        class Client:
            async def __aenter__(self):
                broker.connects += 1
                if password != broker.password:
                    raise aiomqtt.MqttCodeError(5)
                return self

            async def __aexit__(self, *exc):
                return False

            async def subscribe(self, topic):
                broker.subscribed.append(topic)

            async def publish(self, *a, **k):  # never called: the listener only listens
                broker.published.append(a)

        async def stream():
            for i, (t, p) in enumerate(broker.messages):
                if broker.drop_after is not None and i == broker.drop_after and broker.connects == 1:
                    raise aiomqtt.MqttError("Disconnected during message iteration")
                yield Msg(t, p)
            await asyncio.Event().wait()  # then nothing more, until closed

        c = Client()
        c.messages = stream()
        return c


def test_the_listener_subscribes_reads_and_reconnects():
    async def go():
        broker = FakeBroker([named(1, "Range", 2), (f"SEMMETER/{SERIAL}/HA", sense(600))], drop_after=1)
        m = MeterState()
        listener = Listener(m, "example-broker", 1883, "solar-kiosk", "example-kiosk-pw",
                            make_client=broker.client, retry_s=(0.01, 0.01))
        for _ in range(100):
            if m.reading():
                break
            await asyncio.sleep(0.01)
        listener.close()
        return broker, m
    broker, m = asyncio.run(go())
    assert broker.connects == 2  # dropped once, then back
    assert broker.subscribed[:2] == ["SEMMETER/+/HA", "homeassistant/sensor/+/config"] and broker.published == []
    assert m.reading().circuits[0].watts == 1200.0 and m.error is None


def test_the_listener_says_why_it_cant_connect():
    async def go():
        m = MeterState()
        listener = Listener(m, "example-broker", 1883, "solar-kiosk", "wrong",
                            make_client=FakeBroker([]).client, retry_s=(0.01, 0.01))
        await asyncio.sleep(0.05)
        listener.close()
        return m
    assert "didn't accept" in asyncio.run(go()).problem()


def test_the_settings_page_test_lists_the_circuits():
    broker = FakeBroker([named(1, "Range", 2), named(2, "Den"), ("SEMMETER/EXAMPLE02/HA", sense(1)),
                         (f"SEMMETER/{SERIAL}/HA", sense(600, 40))])
    r = asyncio.run(checks.check_circuits("example-broker", 1883, "solar-kiosk", "example-kiosk-pw", serial=SERIAL,
                                          listen_s=1, make_client=broker.client))
    assert r.ok and SERIAL in r.title and "2 circuits: Range, Den" in r.detail and "1 other meter" in r.detail
    assert r.data["serial"] == SERIAL and r.data["circuits"][0] == {"channel": 1, "name": "Range", "watts": 1200.0}
    assert broker.published == []


def test_the_settings_page_test_without_names_a_meter_or_the_right_login():
    broker = FakeBroker([(f"SEMMETER/{SERIAL}/HA", sense(600))])
    r = asyncio.run(checks.check_circuits("example-broker", 1883, "solar-kiosk", "example-kiosk-pw", listen_s=1,
                                          make_client=broker.client))
    assert r.ok and "names aren't on the broker" in r.detail and not r.data["named"]
    r = asyncio.run(checks.check_circuits("example-broker", 1883, "solar-kiosk", "example-kiosk-pw", listen_s=0.05,
                                          make_client=FakeBroker([]).client))
    assert not r.ok and "no SEM-Meter" in r.title
    r = asyncio.run(checks.check_circuits("example-broker", 1883, "solar-kiosk", "wrong", listen_s=0.05,
                                          make_client=FakeBroker([]).client))
    assert not r.ok and r.login_failed and "step 1" in r.detail
