"""
IOT_SMART_HOME - device emulators

One script, every device from config.py:
    python emulator.py dht_living          # DHT temperature / humidity sensor
    python emulator.py gas_kitchen         # gas / smoke sensor (slider = leak)
    python emulator.py door_entrance       # door push-button / reed switch
    python emulator.py relay_ac            # relay actuators
    python emulator.py relay_vent
    python emulator.py relay_siren
Add --headless to run without a window (DHT/GAS keep publishing, relays obey).

Physical feedback between devices is emulated too: when relay_ac is ON the DHT
emulator cools down, when relay_vent is ON the gas emulator shows 60 % less gas.
"""
import argparse
import os
import json
import random
import sys
import time

import config as C
import mqtt_compat
from devices import make_model


class EmulatorCore:
    """MQTT + device model, no GUI."""

    def __init__(self, name, on_change=None, seed=None):
        meta = {**C.SENSORS, **C.ACTUATORS}.get(name)
        if meta is None:
            raise SystemExit(f"unknown device '{name}'. Known: {', '.join({**C.SENSORS, **C.ACTUATORS})}")
        self.name, self.kind = name, meta["type"]
        self.period = meta.get("period", 5)
        self.model = make_model(self.kind, seed)
        self.on_change = on_change or (lambda data: None)
        self.connected = False
        self.client = mqtt_compat.new_client(f"emu_{name}_{C.HOME_ID}_{random.randint(0, 99999)}", name)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

    def start(self):
        self.client.connect_async(C.BROKER, C.PORT, keepalive=C.KEEPALIVE)   # don't block the window
        self.client.loop_start()

    def stop(self):
        self.client.loop_stop()
        self.client.disconnect()

    def _on_connect(self, client, userdata, flags, rc):
        self.connected = rc == 0
        if not self.connected:
            return
        mqtt_compat.announce_online(client, self.name)
        if self.kind == "RELAY":
            client.subscribe(C.cmd_topic(self.name), 1)
            self.publish_state()
        elif self.kind == "DHT":
            client.subscribe(C.sts_topic("relay_ac"), 1)      # feedback: AC cools the room
        elif self.kind == "GAS":
            client.subscribe(C.sts_topic("relay_vent"), 1)    # feedback: ventilation

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        if self.kind == "RELAY" and msg.topic == C.cmd_topic(self.name):
            if self.model.apply(data):
                self.publish_state()
        elif self.kind == "DHT":
            self.model.cooling = data.get("state") == "ON"
        elif self.kind == "GAS":
            self.model.ventilation = data.get("state") == "ON"

    # ---------------------------------------------------------- publishing
    def publish_state(self):
        data = {"device": self.name, **self.model.read(), "ts": round(time.time(), 1)}
        topic = C.sts_topic(self.name) if self.kind == "RELAY" else C.sensor_topic(self.name)
        self.client.publish(topic, json.dumps(data), qos=1, retain=self.kind == "RELAY")
        self.on_change(data)
        return data

    def tick(self):
        """Called every `period` seconds for sensors (DOOR sends a periodic heartbeat)."""
        if self.kind != "RELAY" and self.connected:
            return self.publish_state()

    def press(self):
        """Door button."""
        if self.kind == "DOOR":
            self.model.press()
            return self.publish_state()


# ============================================================== GUI
def run_gui(name):
    from PyQt5.QtCore import Qt, QTimer, QObject, pyqtSignal
    from PyQt5.QtWidgets import (QApplication, QWidget, QFormLayout, QLabel, QPushButton, QSlider)

    class Bridge(QObject):
        changed = pyqtSignal(dict)

    import theme
    app = QApplication(sys.argv)
    theme.apply(app)
    bridge = Bridge()
    core = EmulatorCore(name, on_change=bridge.changed.emit)
    meta = {**C.SENSORS, **C.ACTUATORS}[name]

    w = QWidget()
    w.setWindowTitle(f"{name}  [{core.kind}]")
    form = QFormLayout(w); form.setContentsMargins(18, 16, 18, 16); form.setVerticalSpacing(10)
    lamp = QLabel("Offline"); lamp.setStyleSheet(theme.pill(theme.MUTED))
    form.addRow("Room", QLabel(meta.get("room", "")))
    form.addRow("Broker", QLabel(f"{C.BROKER}:{C.PORT}"))
    form.addRow("Connection", lamp)
    value = QLabel("-"); value.setStyleSheet(f"font-family:'{theme.READOUT_FONT}';font-size:20px")
    form.addRow("Value", value)

    if core.kind == "DHT":
        s = QSlider(Qt.Horizontal); s.setRange(0, 15)
        s.valueChanged.connect(lambda v: setattr(core.model, "heat", float(v)))
        form.addRow("Heat wave +C", s)
    elif core.kind == "GAS":
        s = QSlider(Qt.Horizontal); s.setRange(0, 1000)
        s.valueChanged.connect(lambda v: setattr(core.model, "leak", float(v)))
        form.addRow("Gas leak ppm", s)
    elif core.kind == "DOOR":
        b = QPushButton("OPEN / CLOSE door")
        b.clicked.connect(core.press)
        form.addRow("Button", b)

    def show(data):
        if core.kind == "RELAY":
            on = data["state"] == "ON"
            value.setText(data["state"])
            value.setStyleSheet(theme.pill(theme.ALARM if name == "relay_siren" else theme.ACCENT, solid=True)
                                if on else theme.pill(theme.MUTED))
        else:
            value.setText(", ".join(f"{k}={v}" for k, v in data.items() if k not in ("device", "ts")))
    bridge.changed.connect(show)

    def refresh_lamp():
        lamp.setText("Online" if core.connected else "Offline")
        lamp.setStyleSheet(theme.pill(theme.OK if core.connected else theme.MUTED))
    QTimer(w, timeout=refresh_lamp).start(500)
    QTimer(w, timeout=core.tick).start(core.period * 1000)

    core.start()
    w.resize(360, 200); theme.dark_titlebar(w); w.show()
    slot = os.environ.get("DEMO_SLOT")          # set by demo_launcher.py: tile the windows on the right
    if slot is not None:
        g = app.primaryScreen().availableGeometry()
        i = int(slot); cw, ch = g.width() // 4, g.height() // 3
        rect = (g.right() - (2 - i // 3) * cw + 8, g.top() + (i % 3) * ch + 32, cw - 16, ch - 40)
        w.setGeometry(*rect)
        QTimer.singleShot(800, lambda: w.setGeometry(*rect))   # again once shown: Windows may move a new window
    code = app.exec_()
    core.stop()
    sys.exit(code)


def run_headless(name):
    core = EmulatorCore(name, on_change=lambda d: print(time.strftime("%H:%M:%S"), d))
    core.start()
    try:
        while True:
            time.sleep(core.period)
            core.tick()
    except KeyboardInterrupt:
        core.stop()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("device", choices=list({**C.SENSORS, **C.ACTUATORS}))
    ap.add_argument("--headless", action="store_true")
    a = ap.parse_args()
    (run_headless if a.headless else run_gui)(a.device)
