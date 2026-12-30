"""
Unit + end-to-end tests (no broker / network needed).

    python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import config as C                       # noqa: E402
from rules import RuleEngine             # noqa: E402
from database import Database            # noqa: E402
from devices import Relay, DoorSensor, GasSensor   # noqa: E402
import fake_mqtt                         # noqa: E402


def acts(actions, kind):
    return [a for a in actions if a[0] == kind]


class TestRules(unittest.TestCase):
    def setUp(self):
        self.r = RuleEngine()

    def test_ac_hysteresis(self):
        self.assertEqual(self.r.update("dht_living", {"temperature": 25, "humidity": 50}), [])
        on = self.r.update("dht_living", {"temperature": 28.2, "humidity": 50})
        self.assertIn(("actuate", "relay_ac", "ON", "temperature 28.2 C"), on)
        # 27 C is inside the hysteresis band -> nothing happens
        self.assertEqual(acts(self.r.update("dht_living", {"temperature": 27, "humidity": 50}), "actuate"), [])
        off = self.r.update("dht_living", {"temperature": 25.9, "humidity": 50})
        self.assertEqual(acts(off, "actuate")[0][1:3], ("relay_ac", "OFF"))

    def test_fire_alarm(self):
        out = self.r.update("dht_living", {"temperature": 36, "humidity": 40})
        levels = [a[1] for a in acts(out, "event")]
        self.assertIn("ALARM", levels)
        self.assertIn(("relay_siren", "ON"), [a[1:3] for a in acts(out, "actuate")])

    def test_gas_levels(self):
        w = self.r.update("gas_kitchen", {"gas_ppm": 350})
        self.assertEqual([a[1:3] for a in acts(w, "actuate")], [("relay_vent", "ON")])
        a = self.r.update("gas_kitchen", {"gas_ppm": 700})
        self.assertEqual([x[1:3] for x in acts(a, "actuate")], [("relay_siren", "ON")])
        self.assertEqual(self.r.update("gas_kitchen", {"gas_ppm": 250}), [])     # dead band: stay
        n = self.r.update("gas_kitchen", {"gas_ppm": 120})
        self.assertEqual(sorted(x[1:3] for x in acts(n, "actuate")),
                         [("relay_siren", "OFF"), ("relay_vent", "OFF")])

    def test_gas_alarm_then_warning_then_normal_turns_siren_off(self):
        self.r.update("gas_kitchen", {"gas_ppm": 900})               # ALARM, siren ON
        self.r.update("gas_kitchen", {"gas_ppm": 430})               # still WARNING
        n = self.r.update("gas_kitchen", {"gas_ppm": 90})            # NORMAL
        self.assertIn(("relay_siren", "OFF"), [a[1:3] for a in acts(n, "actuate")])

    def test_intrusion_only_in_away_mode(self):
        out = self.r.update("door_entrance", {"door": "OPEN"})
        self.assertEqual([a[1] for a in acts(out, "event")], ["INFO"])
        self.assertEqual(self.r.update("door_entrance", {"door": "OPEN"}), [])   # heartbeat: no new event
        self.r.update("door_entrance", {"door": "CLOSED"})
        self.r.set_mode("AWAY")
        out = self.r.update("door_entrance", {"door": "OPEN"})
        self.assertEqual(acts(out, "actuate")[0][1:3], ("relay_siren", "ON"))
        reset = self.r.set_mode("HOME")
        self.assertIn(("relay_siren", "OFF"), [a[1:3] for a in acts(reset, "actuate")])

    def test_offline_watchdog(self):
        self.r.update("gas_kitchen", {"gas_ppm": 90}, now=1000)
        self.assertEqual(self.r.check_offline(now=1010), [])
        out = self.r.check_offline(now=1100)
        self.assertEqual(out[0][1], "WARNING")
        self.assertEqual(self.r.check_offline(now=1200), [])           # reported once
        back = self.r.update("gas_kitchen", {"gas_ppm": 90}, now=1201)
        self.assertIn("back online", back[0][3])


class TestDevices(unittest.TestCase):
    def test_relay_formats(self):
        r = Relay()
        r.apply({"state": "ON"}); self.assertTrue(r.on)
        r.apply({"cname": "ONOFF", "value": 0}); self.assertFalse(r.on)
        r.apply({"cmd": "toggle"}); self.assertTrue(r.on)
        self.assertFalse(r.apply({"foo": 1}))

    def test_door_and_gas(self):
        d = DoorSensor(); self.assertEqual(d.press()["door"], "OPEN"); self.assertEqual(d.press()["door"], "CLOSED")
        g = GasSensor(seed=1); g.leak = 500
        high = g.read()["gas_ppm"]; g.ventilation = True
        self.assertLess(g.read()["gas_ppm"], high)


class TestDatabase(unittest.TestCase):
    def test_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            db = Database(os.path.join(d, "t.db"))
            self.assertEqual(db.add_reading("dht_living", {"temperature": 24.5, "humidity": 51, "ts": 1}), 2)
            db.add_reading("door_entrance", {"door": "OPEN", "events": 1})
            db.add_event("ALARM", "gas_kitchen", "leak")
            db.log_actuator("relay_vent", "ON", "test")
            self.assertEqual(len(db.history("dht_living", "temperature")), 1)
            self.assertEqual(db.history("door_entrance", "door_open")[0][1], 1.0)
            s = db.stats()
            self.assertEqual(s["events"], {"ALARM": 1})
            self.assertEqual(dict(s["switches"]), {"relay_vent": 1})
            db.close()


class TestEndToEnd(unittest.TestCase):
    """Emulators + data manager + relays talking through the in-memory broker."""

    def test_full_flow(self):
        broker = fake_mqtt.FakeBroker()
        fake_mqtt.install(broker)
        from emulator import EmulatorCore
        from data_manager import DataManager

        with tempfile.TemporaryDirectory() as d:
            db = Database(os.path.join(d, "e2e.db"))
            dm = DataManager(db=db)
            dm.client.connect(C.BROKER)
            emus = {n: EmulatorCore(n, seed=7) for n in [*C.SENSORS, *C.ACTUATORS]}
            for e in emus.values():
                e.start()

            # 1. heat wave -> AC relay switches ON, DHT feels the cooling
            emus["dht_living"].model.heat = 8
            emus["dht_living"].tick()
            self.assertTrue(emus["relay_ac"].model.on)
            self.assertTrue(emus["dht_living"].model.cooling)

            # 2. gas leak -> ventilation + siren
            emus["gas_kitchen"].model.leak = 1200
            emus["gas_kitchen"].tick()
            self.assertTrue(emus["relay_vent"].model.on)
            self.assertTrue(emus["relay_siren"].model.on)

            # 3. leak stopped -> everything off again
            emus["gas_kitchen"].model.leak = 0
            emus["gas_kitchen"].tick()
            self.assertFalse(emus["relay_vent"].model.on)
            self.assertFalse(emus["relay_siren"].model.on)

            # 4. AWAY mode + door opened -> intrusion alarm
            broker.publish(C.MODE_TOPIC, json.dumps({"mode": "AWAY"}), retain=True)
            emus["door_entrance"].press()
            self.assertTrue(emus["relay_siren"].model.on)
            alarms = [json.loads(p) for t, p in broker.log if t == C.ALARM_TOPIC]
            self.assertTrue(any("INTRUSION" in a["message"] for a in alarms))

            # everything is in the DB
            s = db.stats()
            self.assertGreaterEqual(s["events"].get("ALARM", 0), 2)
            self.assertGreaterEqual(len(s["metrics"]), 3)
            db.close()


class TestThingsBoardBridge(unittest.TestCase):
    """Local MQTT -> ThingsBoard telemetry, and ThingsBoard RPC -> relay command."""

    def test_refused_token_tries_eu_cloud_then_reports(self):
        broker = fake_mqtt.FakeBroker()
        fake_mqtt.install(broker)
        import tb_bridge
        statuses = []
        b = tb_bridge.TBBridge("TOKEN", on_status=lambda ok, text: statuses.append(text))
        self.assertEqual(b.host, "mqtt.thingsboard.cloud")
        b._cloud_connect(b.cloud, None, {}, 5)          # US cloud refuses: the device lives on the EU cloud
        self.assertEqual(b.host, "mqtt.eu.thingsboard.cloud")
        self.assertTrue(b.cloud_ok)                     # retry on the EU host is accepted
        b.cloud_ok = False
        b._cloud_connect(b.cloud, None, {}, 5)          # refused on every host
        b.cloud.on_disconnect(b.cloud, None, 5)         # paho always follows a refusal with a disconnect
        self.assertIn("refused", statuses[-1])          # ... which must not hide the reason
        self.assertTrue(b.refused)                      # Control Center unlocks the token field on this

    def test_flatten(self):
        import tb_bridge
        self.assertEqual(tb_bridge.flatten("dht_living", {"temperature": 30.1, "humidity": 40}),
                         {"temperature": 30.1, "humidity": 40})
        self.assertEqual(tb_bridge.flatten("door_entrance", {"door": "OPEN"}), {"door_open": True})
        self.assertEqual(tb_bridge.flatten("relay_ac", {"state": "ON"}), {"relay_ac": True})

    def test_bridge_both_ways(self):
        broker = fake_mqtt.FakeBroker()
        fake_mqtt.install(broker)
        import tb_bridge
        b = tb_bridge.TBBridge("TESTTOKEN")
        b.start()
        self.assertTrue(b.cloud_ok)
        broker.publish(C.sensor_topic("gas_kitchen"), json.dumps({"gas_ppm": 812}), retain=False)
        sent = [json.loads(p) for t, p in broker.log if t == "v1/devices/me/telemetry"]
        self.assertIn({"gas_ppm": 812}, sent)
        broker.publish("v1/devices/me/rpc/request/7",
                       json.dumps({"method": "setRelay", "params": {"relay": "relay_vent", "state": True}}), retain=False)
        cmds = [json.loads(p) for t, p in broker.log if t == C.cmd_topic("relay_vent")]
        self.assertEqual(cmds[-1]["state"], "ON")
        self.assertTrue(any(t == "v1/devices/me/rpc/response/7" for t, _ in broker.log))
        broker.publish("v1/devices/me/rpc/request/8", json.dumps({"method": "set_relay_ac", "params": True}), retain=False)
        cmds = [json.loads(p) for t, p in broker.log if t == C.cmd_topic("relay_ac")]
        self.assertEqual(cmds[-1]["state"], "ON")


class ThemeTest(unittest.TestCase):
    def test_palette(self):
        import theme
        self.assertEqual(theme.BG, "#0f172a"); self.assertEqual(theme.SURFACE, "#1e293b")
        self.assertEqual(theme.LEVEL, {"INFO": theme.OK, "WARNING": theme.WARN, "ALARM": theme.ALARM})
        self.assertEqual(len({theme.OK, theme.WARN, theme.ALARM}), 3)   # levels never share a colour
        lum = lambda h: sum(int(h[i:i + 2], 16) for i in (1, 3, 5)) / 3
        for tint in theme.LEVEL_TINT.values():
            self.assertLess(lum(tint), 90)          # dark tint, light text stays readable
        self.assertIn("border-radius", theme.pill(theme.OK))
        self.assertIn("QGroupBox", theme.QSS)

    def test_keyboard_focus_visible(self):
        import theme
        self.assertIn("QPushButton:focus", theme.QSS)

    def test_row_tint_paints(self):
        """A per-level item background must survive the stylesheet (a ::item border used to cancel it)."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        if os.name == "nt":       # offscreen Qt looks for fonts in its own folder; point it at Windows' fonts
            os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))
        from PyQt5.QtGui import QColor
        from PyQt5.QtWidgets import QApplication, QTableWidget, QTableWidgetItem
        import theme
        app = QApplication.instance() or QApplication([])
        theme.apply(app)
        table = QTableWidget(1, 1); table.resize(200, 80)
        item = QTableWidgetItem(""); item.setBackground(QColor(theme.LEVEL_TINT["ALARM"])); table.setItem(0, 0, item)
        rect = table.visualItemRect(item)
        pixel = table.viewport().grab().toImage().pixelColor(rect.center())
        self.assertEqual(pixel.name(), theme.LEVEL_TINT["ALARM"])

    def test_short_span_shows_seconds(self):
        import gui
        self.assertEqual(gui.time_format(120), "%H:%M:%S")     # minutes of data: avoid repeated HH:MM ticks
        self.assertEqual(gui.time_format(6 * 3600), "%H:%M")


if __name__ == "__main__":
    unittest.main(verbosity=2)
