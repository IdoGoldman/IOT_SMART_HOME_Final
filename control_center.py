"""
IOT_SMART_HOME - Control Center (one window to run the whole demo)

  * Start / stop the system: data manager (no window, log in data_manager.log)
    and the main dashboard (gui.py)
  * All 6 device emulators in one window: DHT + heat-wave slider, GAS + leak
    slider, DOOR button, and the 3 relays with live ON/OFF lamps
  * One-click scenarios: heat wave, gas leak, burglar, reset
  * Optional ThingsBoard cloud bridge (token pasted from the clipboard)

    python control_center.py               (add --autostart to start the system at once)
The single-device emulator (emulator.py) still works on its own as before.
"""
import json
import os
import subprocess
import sys
import time

from PyQt5.QtCore import Qt, QTimer, QObject, pyqtSignal
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QGroupBox,
                             QLabel, QPushButton, QSlider, QListWidget, QListWidgetItem, QLineEdit, QSizePolicy)
from PyQt5.QtGui import QColor

import config as C
import mqtt_compat
import theme
from emulator import EmulatorCore
import tb_bridge

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
PYW = PY.replace("python.exe", "pythonw.exe") if os.path.exists(PY.replace("python.exe", "pythonw.exe")) else PY
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
VALUE_CSS = f"font-family:'{theme.READOUT_FONT}';font-size:21px;color:{{}}"


class Bus(QObject):
    device = pyqtSignal(str, dict)       # emulator name, data
    alarm = pyqtSignal(dict)
    tb = pyqtSignal(bool, str)


def lamp(label, ok, on_text="Online", off_text="Offline", on_color=theme.OK, off_color=theme.MUTED):
    label.setText(on_text if ok else off_text)
    label.setStyleSheet(theme.pill(on_color if ok else off_color))


class ControlCenter(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"Smart Home Control Center - home {C.HOME_ID}")
        self.bus = Bus()
        self.bus.device.connect(self.on_device)
        self.bus.alarm.connect(self.on_alarm)
        self.bus.tb.connect(self.on_tb)
        self.manager = self.gui = None
        self.bridge = None
        self.cores = {name: EmulatorCore(name, on_change=lambda d, n=name: self.bus.device.emit(n, d))
                      for name in list(C.SENSORS) + list(C.ACTUATORS)}
        self.mode = "HOME"
        self._build()
        self._listener()
        for core in self.cores.values():
            core.start()
            if core.kind != "RELAY":
                QTimer(self, timeout=core.tick).start(core.period * 1000)
        QTimer(self, timeout=self.refresh).start(700)

    # ============================================================ layout
    def _build(self):
        root = QVBoxLayout(self); root.setContentsMargins(20, 14, 20, 14); root.setSpacing(10)
        title = QLabel("Smart Home Control Center"); title.setProperty("role", "title")
        root.addWidget(title)

        # ---- system
        box = QGroupBox("1. System")
        g = QGridLayout(box); g.setVerticalSpacing(8)
        self.btn_start = QPushButton("▶  Start system"); self.btn_start.setProperty("kind", "primary")
        self.btn_start.clicked.connect(self.start_system)
        self.btn_stop = QPushButton("■  Stop system")
        self.btn_stop.clicked.connect(self.stop_system)
        self.btn_gui = QPushButton("Open dashboard")
        self.btn_gui.clicked.connect(self.open_gui)
        self.lbl_mgr, self.lbl_gui, self.lbl_broker = QLabel(), QLabel(), QLabel()
        g.addWidget(self.btn_start, 0, 0); g.addWidget(self.btn_stop, 0, 1); g.addWidget(self.btn_gui, 0, 2)
        status = QHBoxLayout(); status.setSpacing(8)
        for text, lab in (("Broker", self.lbl_broker), ("Data manager", self.lbl_mgr), ("Dashboard", self.lbl_gui)):
            name = QLabel(text); name.setProperty("role", "muted")
            status.addWidget(name); status.addWidget(lab); status.addSpacing(14)
        status.addStretch()
        g.addLayout(status, 1, 0, 1, 3)
        root.addWidget(box)

        # ---- devices
        box = QGroupBox("2. Devices (emulators)")
        g = QGridLayout(box); g.setVerticalSpacing(8); g.setHorizontalSpacing(14)
        self.val, self.dot = {}, {}
        row = 0
        for name, core in self.cores.items():
            meta = {**C.SENSORS, **C.ACTUATORS}[name]
            dot = QLabel(); self.dot[name] = dot
            val = QLabel("-"); val.setStyleSheet(VALUE_CSS.format(theme.MUTED)); self.val[name] = val
            g.addWidget(QLabel(f"{name}&nbsp;&nbsp;<span style='color:{theme.MUTED}'>{meta.get('room', '')}</span>"),
                        row, 0)
            g.addWidget(dot, row, 1, Qt.AlignLeft | Qt.AlignVCenter)
            g.addWidget(val, row, 2, Qt.AlignLeft | Qt.AlignVCenter)
            if core.kind == "DHT":
                self.s_heat = QSlider(Qt.Horizontal); self.s_heat.setRange(0, 15)
                self.s_heat.valueChanged.connect(self._heat)
                self.l_heat = QLabel("heat +0 °C")
                g.addWidget(self.l_heat, row, 3); g.addWidget(self.s_heat, row, 4)
            elif core.kind == "GAS":
                self.s_gas = QSlider(Qt.Horizontal); self.s_gas.setRange(0, 1000)
                self.s_gas.valueChanged.connect(self._gas)
                self.l_gas = QLabel("leak 0 ppm")
                g.addWidget(self.l_gas, row, 3); g.addWidget(self.s_gas, row, 4)
            elif core.kind == "DOOR":
                b = QPushButton("OPEN / CLOSE door"); b.clicked.connect(core.press)
                g.addWidget(b, row, 3, 1, 2)
            row += 1
        g.setColumnStretch(4, 1)
        root.addWidget(box)

        # ---- scenarios
        box = QGroupBox("3. Demo scenarios (one click)")
        h = QHBoxLayout(box); h.setSpacing(8)
        for text, fn, color in [("🔥 Heat wave", self.sc_heat, theme.WARN), ("💨 Gas leak", self.sc_gas, theme.ALARM),
                                ("🚪 Burglar", self.sc_burglar, theme.ALARM),
                                ("↺ Reset all", self.sc_reset, theme.OK)]:
            b = QPushButton(text); b.clicked.connect(fn)
            if fn == self.sc_burglar:
                b.setToolTip("Switches to AWAY mode, then opens the door")
            b.setStyleSheet(f"border-color:{color};color:{color}")
            h.addWidget(b)
        self.lbl_mode = QLabel()
        h.addWidget(self.lbl_mode)
        root.addWidget(box)

        # ---- cloud
        box = QGroupBox("4. ThingsBoard cloud (optional)")
        h = QHBoxLayout(box); h.setSpacing(8)
        self.ed_token = QLineEdit(); self.ed_token.setEchoMode(QLineEdit.Password)
        self.ed_token.setPlaceholderText("Device access token")
        self.ed_token.setToolTip("ThingsBoard: device > 'Copy access token', paste here. Kept in memory only.")
        self.ed_token.returnPressed.connect(lambda: None if self.bridge else self.toggle_tb())
        self.btn_tb = QPushButton("Connect ThingsBoard")
        self.btn_tb.clicked.connect(self.toggle_tb)
        self.lbl_tb = QLabel(); self.lbl_tb.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        h.addWidget(self.ed_token, 1); h.addWidget(self.btn_tb); h.addWidget(self.lbl_tb, 1)
        root.addWidget(box)
        self.on_tb(False, "not connected")

        # ---- events
        box = QGroupBox("Info / Warning / Alarm (from the data manager)")
        v = QVBoxLayout(box)
        self.events = QListWidget()
        v.addWidget(self.events)
        root.addWidget(box, 1)

    # ============================================================ MQTT listener (alarms, mode, apps)
    def _listener(self):
        self.apps_online = {}
        self.cli = mqtt_compat.new_client(f"cc_{C.HOME_ID}_{int(time.time()) % 10000}")
        self.cli.on_connect = lambda c, u, f, rc: c.subscribe(
            [(C.ALARM_TOPIC, 1), (C.MODE_TOPIC, 1), (C.STATUS_TOPIC.format(app="+"), 1)]) if rc == 0 else None
        self.cli.on_message = self._on_msg
        self.cli.connect_async(C.BROKER, C.PORT, keepalive=C.KEEPALIVE)
        self.cli.loop_start()

    def _on_msg(self, client, userdata, msg):
        try:
            d = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        if msg.topic == C.MODE_TOPIC:
            self.mode = d.get("mode", "HOME")
        elif "/status/" in msg.topic:
            self.apps_online[d.get("app")] = bool(d.get("online"))
        else:
            self.bus.alarm.emit(d)

    # ============================================================ handlers
    def on_device(self, name, d):
        if "temperature" in d:
            t = d["temperature"]
            self.val[name].setText(f"{t} °C   {d.get('humidity')} %")
            c = theme.ALARM if t >= C.TEMP_ALARM else theme.WARN if t >= C.TEMP_AC_ON else theme.TEXT
            self.val[name].setStyleSheet(VALUE_CSS.format(c))
        elif "gas_ppm" in d:
            g = d["gas_ppm"]
            self.val[name].setText(f"{g:.0f} ppm")
            c = theme.ALARM if g >= C.GAS_ALARM else theme.WARN if g >= C.GAS_WARNING else theme.TEXT
            self.val[name].setStyleSheet(VALUE_CSS.format(c))
        elif "door" in d:
            self.val[name].setText(d["door"].capitalize())
            self.val[name].setStyleSheet(VALUE_CSS.format(theme.WARN if d["door"] == "OPEN" else theme.TEXT))
        elif "state" in d:
            on = d["state"] == "ON"
            self.val[name].setText(d["state"])
            self.val[name].setStyleSheet(theme.pill(theme.ALARM if name == "relay_siren" else theme.ACCENT, solid=True)
                                         if on else theme.pill(theme.MUTED))

    def on_alarm(self, d):
        level = d.get("level", "INFO")
        item = QListWidgetItem(f"{time.strftime('%H:%M:%S')}   {level:<7}   {d.get('source', '')}: {d.get('message', '')}")
        item.setBackground(QColor(theme.LEVEL_TINT.get(level, theme.SURFACE)))
        item.setForeground(QColor(theme.LEVEL.get(level, theme.TEXT)))
        self.events.insertItem(0, item)
        if level == "ALARM":
            QApplication.beep()

    def on_tb(self, ok, text):
        if self.bridge and self.bridge.refused:         # wrong token: unlock the field for another one
            self.bridge.on_status = lambda *a: None     # keep the "refused" message, not "stopped"
            self.bridge.stop(); self.bridge = None
        lamp(self.lbl_tb, ok, f"Cloud: {text}", text)
        self.lbl_tb.setToolTip(self.lbl_tb.text())
        self.btn_tb.setText("Disconnect ThingsBoard" if self.bridge else "Connect ThingsBoard")
        self.ed_token.setEnabled(self.bridge is None)

    def refresh(self):
        for name, core in self.cores.items():
            lamp(self.dot[name], core.connected)
        lamp(self.lbl_broker, self.cli.is_connected(), f"{C.BROKER}:{C.PORT}", "Not connected")
        mgr = self.manager is not None and self.manager.poll() is None
        lamp(self.lbl_mgr, mgr or self.apps_online.get("data_manager", False), "Running", "Stopped")
        gui = self.gui is not None and self.gui.poll() is None
        lamp(self.lbl_gui, gui, "Open", "Closed")
        lamp(self.lbl_mode, self.mode == "HOME", "Mode: HOME", "Mode: AWAY", theme.OK, theme.ALARM)
        if self.bridge and self.bridge.cloud_ok:
            region = "EU" if ".eu." in self.bridge.host else "US"
            self.lbl_tb.setText(f"Cloud {region}: {self.bridge.sent} messages sent")
            self.lbl_tb.setToolTip(f"{self.bridge.host}: {self.bridge.sent} messages sent")

    # ============================================================ system
    def start_system(self):
        if self.manager is None or self.manager.poll() is not None:
            log = open(os.path.join(HERE, "data_manager.log"), "a")
            self.manager = subprocess.Popen([PY, "-u", "data_manager.py"], cwd=HERE, stdout=log,
                                            stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        QTimer.singleShot(1500, self.open_gui)

    def open_gui(self):
        if self.gui is None or self.gui.poll() is not None:
            self.gui = subprocess.Popen([PYW, "gui.py"], cwd=HERE, env={**os.environ, "DEMO_SLOT": "gui"})

    def stop_system(self):
        for p in (self.gui, self.manager):
            if p is not None and p.poll() is None:
                p.terminate()
        self.gui = self.manager = None

    # ============================================================ scenarios
    def _heat(self, v):
        self.cores["dht_living"].model.heat = float(v); self.l_heat.setText(f"heat +{v} °C")

    def _gas(self, v):
        self.cores["gas_kitchen"].model.leak = float(v); self.l_gas.setText(f"leak {v} ppm")

    def _publish_now(self, name):
        self.cores[name].tick()

    def set_mode(self, mode):
        self.cli.publish(C.MODE_TOPIC, json.dumps({"mode": mode}), qos=1, retain=True)
        self.mode = mode

    def sc_heat(self):
        self.s_heat.setValue(10); self._publish_now("dht_living")

    def sc_gas(self):
        self.s_gas.setValue(800); self._publish_now("gas_kitchen")

    def sc_burglar(self):
        self.set_mode("AWAY")
        door = self.cores["door_entrance"]
        QTimer.singleShot(1500, lambda: None if door.model.is_open else door.press())

    def sc_reset(self):
        self.s_heat.setValue(0); self.s_gas.setValue(0)
        door = self.cores["door_entrance"]
        if door.model.is_open:
            door.press()
        self.set_mode("HOME")
        self._publish_now("dht_living"); self._publish_now("gas_kitchen")

    # ============================================================ ThingsBoard
    def toggle_tb(self):
        if self.bridge:
            self.bridge.stop(); self.bridge = None
            self.on_tb(False, "not connected"); return
        token = self.ed_token.text().strip()        # typed each time, never written to disk
        if not token:
            self.on_tb(False, "paste the device access token first")
            return
        self.bridge = tb_bridge.TBBridge(token, on_status=lambda ok, t: self.bus.tb.emit(ok, t))
        self.bridge.start()
        self.on_tb(False, "connecting ...")

    # ============================================================ close
    def closeEvent(self, e):
        if self.bridge:
            self.bridge.stop()
        for core in self.cores.values():
            try:
                core.stop()
            except Exception:
                pass
        self.stop_system()
        self.cli.loop_stop()
        super().closeEvent(e)


if __name__ == "__main__":
    os.chdir(HERE)
    app = QApplication(sys.argv)
    theme.apply(app)
    w = ControlCenter(); theme.dark_titlebar(w)
    ag = app.primaryScreen().availableGeometry()
    w.setGeometry(ag.left() + ag.width() // 2 + 8, ag.top() + 32, ag.width() // 2 - 16, ag.height() - 40)
    w.show()
    if "--autostart" in sys.argv:
        QTimer.singleShot(500, w.start_system)
    sys.exit(app.exec_())
