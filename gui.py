"""
IOT_SMART_HOME - main GUI (dashboard)

  * live tiles: temperature, humidity, gas, door
  * relay panel: state of AC / ventilation / siren + manual ON / OFF
  * security mode HOME / AWAY (retained message -> data manager)
  * Info / Warning / Alarm window (live from the data manager + history from DB)
  * history charts and statistics read from the SQLite DB
  * online / offline status of every app (Last-Will messages)

    python gui.py
"""
import datetime
import json
import os
import random
import sys

from PyQt5.QtCore import Qt, QObject, QTimer, pyqtSignal
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QApplication, QMainWindow, QWidget, QLabel, QPushButton, QGroupBox,
                             QGridLayout, QHBoxLayout, QVBoxLayout, QTabWidget, QTableWidget,
                             QTableWidgetItem, QHeaderView, QComboBox)

import config as C
import mqtt_compat
import theme
from database import Database


def time_format(span_seconds):
    """Chart time axis: with under 30 min of data, HH:MM alone would repeat on every tick."""
    return "%H:%M:%S" if span_seconds < 1800 else "%H:%M"


class Bus(QObject):
    """Moves paho callbacks (network thread) into the Qt GUI thread."""
    message = pyqtSignal(str, dict)
    connection = pyqtSignal(bool)


class Tile(QGroupBox):
    def __init__(self, title, unit=""):
        super().__init__(title)
        self.unit = unit
        self.value = QLabel("--"); self.value.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.sub = QLabel(""); self.sub.setProperty("role", "muted")
        lay = QVBoxLayout(self); lay.setSpacing(2); lay.addWidget(self.value); lay.addWidget(self.sub)
        self.set("--", theme.MUTED)

    def set(self, text, color, sub=""):
        self.value.setText(f"{text}{self.unit}")       # refresh_banner() parses the number before the space
        self.value.setStyleSheet(f"font-family:'{theme.READOUT_FONT}';font-size:40px;color:{color}")
        self.sub.setText(sub)


class SmartHomeGUI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"IOT Smart Home - home {C.HOME_ID}")
        self.resize(1100, 720)
        if os.environ.get("DEMO_SLOT") is not None:     # demo_launcher.py: GUI on the left half
            ag = QApplication.primaryScreen().availableGeometry()
            self.setGeometry(ag.left() + 8, ag.top() + 32, ag.width() // 2 - 16, ag.height() - 40)
        self.bus = Bus()
        self.bus.message.connect(self.on_message)
        self.bus.connection.connect(self.on_connection)
        self.db = None
        self.mode = "HOME"
        self.last_event = {}
        self._build()
        self._load_history()
        self._connect()
        QTimer(self, timeout=self.refresh_db_views).start(10_000)

    # ============================================================ UI
    def _build(self):
        root = QVBoxLayout(); root.setContentsMargins(20, 16, 20, 8); root.setSpacing(14)

        # --- header
        head = QHBoxLayout(); head.setSpacing(8)
        self.lamp = QLabel(); self._lamp(False)
        self.lb_mode = QLabel(); self.lb_mode.setProperty("role", "muted")
        self.btn_home = QPushButton("Home"); self.btn_home.clicked.connect(lambda: self.set_mode("HOME"))
        self.btn_away = QPushButton("Away (armed)"); self.btn_away.clicked.connect(lambda: self.set_mode("AWAY"))
        title = QLabel("Smart Home Monitor"); title.setProperty("role", "title")
        home = QLabel(f"Home {C.HOME_ID}"); home.setProperty("role", "muted")
        names = QVBoxLayout(); names.setSpacing(0); names.addWidget(title); names.addWidget(home)
        head.addLayout(names); head.addStretch(); head.addWidget(self.lb_mode)
        head.addWidget(self.btn_home); head.addWidget(self.btn_away); head.addSpacing(10); head.addWidget(self.lamp)
        root.addLayout(head)
        self._show_mode()

        # --- banner
        self.banner = QLabel(); self._banner("INFO", "All systems normal")
        root.addWidget(self.banner)

        # --- tiles
        tiles = QHBoxLayout(); tiles.setSpacing(14)
        self.t_temp, self.t_hum = Tile("Temperature", " °C"), Tile("Humidity", " %")
        self.t_gas, self.t_door = Tile("Gas in kitchen", " ppm"), Tile("Entrance door")
        for t in (self.t_temp, self.t_hum, self.t_gas, self.t_door):
            tiles.addWidget(t)
        root.addLayout(tiles)

        # --- relays + device status
        mid = QHBoxLayout(); mid.setSpacing(14)
        rel = QGroupBox("Relays"); g = QGridLayout(rel); g.setVerticalSpacing(10); g.setHorizontalSpacing(10)
        self.relay_lbl = {}
        for row, (name, meta) in enumerate(C.ACTUATORS.items()):
            lab = QLabel("?"); lab.setAlignment(Qt.AlignCenter); lab.setMinimumWidth(64)
            self.relay_lbl[name] = lab; self._relay(name, "?")
            on, off = QPushButton("On"), QPushButton("Off")
            on.clicked.connect(lambda _, n=name: self.manual_relay(n, "ON"))
            off.clicked.connect(lambda _, n=name: self.manual_relay(n, "OFF"))
            g.addWidget(QLabel(f"{meta['label']}<br><span style='color:{theme.MUTED}'>{meta['room']}</span>"), row, 0)
            g.addWidget(lab, row, 1, Qt.AlignVCenter); g.addWidget(on, row, 2); g.addWidget(off, row, 3)
        g.setColumnStretch(0, 1)
        mid.addWidget(rel, 3)

        st = QGroupBox("Online"); self.status_grid = QVBoxLayout(st); self.status_grid.setSpacing(4)
        self.status_lbl = {}
        for name in ["data_manager", *C.SENSORS, *C.ACTUATORS]:
            lab = QLabel(); self.status_lbl[name] = lab; self._dot(name, theme.OFF)
            self.status_grid.addWidget(lab)
        mid.addWidget(st, 1)
        root.addLayout(mid)

        # --- tabs: alarms / charts / statistics
        self.tabs = QTabWidget()
        self.events = QTableWidget(0, 4)
        self.events.setHorizontalHeaderLabels(["Time", "Level", "Source", "Message"])
        self.events.horizontalHeader().setSectionResizeMode(3, QHeaderView.Stretch)
        self.stats = QTableWidget(0, 6)
        self.stats.setHorizontalHeaderLabels(["Device", "Metric", "Samples", "Min", "Avg", "Max"])
        self.stats.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        for table in (self.events, self.stats):
            table.setShowGrid(False); table.verticalHeader().setVisible(False)
            table.verticalHeader().setDefaultSectionSize(34)
            table.horizontalHeader().setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
            table.setSelectionBehavior(QTableWidget.SelectRows)
        self.tabs.addTab(self.events, "Info / Warning / Alarm")
        self.tabs.addTab(self._chart_tab(), "History charts")
        self.tabs.addTab(self.stats, "Statistics (24 h)")
        root.addWidget(self.tabs, 1)

        cw = QWidget(); cw.setLayout(root); self.setCentralWidget(cw)
        self.statusBar().setSizeGripEnabled(False)
        self.statusBar().showMessage(f"Broker {C.BROKER}:{C.PORT}  |  DB {C.DB_FILE}")

    def _chart_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(14, 14, 14, 10)
        top = QHBoxLayout(); top.setSpacing(8)
        self.cb_metric = QComboBox()
        self.cb_metric.addItems(["dht_living/temperature", "dht_living/humidity", "gas_kitchen/gas_ppm"])
        self.cb_range = QComboBox(); self.cb_range.addItems(["15 min", "1 hour", "6 hours", "24 hours"])
        self.cb_metric.currentIndexChanged.connect(self.draw_chart)
        self.cb_range.currentIndexChanged.connect(self.draw_chart)
        for text, box in (("Series", self.cb_metric), ("Range", self.cb_range)):
            lab = QLabel(text); lab.setProperty("role", "muted")
            top.addWidget(lab); top.addWidget(box); top.addSpacing(10)
        top.addStretch()
        lay.addLayout(top)
        try:
            from matplotlib.backends.backend_qt5agg import FigureCanvasQTAgg
            from matplotlib.figure import Figure
            self.fig = Figure(figsize=(8, 3), tight_layout=True, facecolor=theme.SURFACE)
            self.canvas = FigureCanvasQTAgg(self.fig)
            lay.addWidget(self.canvas)
        except ImportError:
            self.fig = None
            lay.addWidget(QLabel("matplotlib is not installed - pip install matplotlib"))
        return w

    # small style helpers
    def _lamp(self, ok):
        self.lamp.setText("●  Broker online" if ok else "●  Broker offline")
        self.lamp.setStyleSheet(theme.pill(theme.OK if ok else theme.MUTED))

    def _banner(self, level, text):
        color = theme.LEVEL[level]
        self.banner.setText(f"●   {text}")
        look = (f"background:{color};color:#ffffff;border:1px solid {color}" if level == "ALARM" else
                f"background:{theme.LEVEL_TINT[level]};color:{color};border:1px solid {theme.LEVEL_TINT[level]};"
                f"border-left:4px solid {color}")
        self.banner.setStyleSheet(f"{look};font-family:'{theme.TITLE_FONT}';font-size:21px;"
                                  "padding:12px 18px;border-radius:12px")

    def _relay(self, name, state):
        """Label text stays exactly ON / OFF / ? - refresh_banner() reads it."""
        self.relay_lbl[name].setText(state)
        if state == "ON":
            look = theme.pill(theme.ALARM if name == "relay_siren" else theme.ACCENT, solid=True)
        else:
            look = theme.pill(theme.MUTED if state == "OFF" else theme.OFF)
        self.relay_lbl[name].setStyleSheet(look)

    def _dot(self, name, color):
        self.status_lbl[name].setText(f"<span style='color:{color}'>●</span>&nbsp;&nbsp;{name}")

    def _show_mode(self):
        self.lb_mode.setText(f"Security mode: <b>{self.mode}</b>")
        for btn, mode, color in ((self.btn_home, "HOME", theme.OK), (self.btn_away, "AWAY", theme.ALARM)):
            level = "INFO" if mode == "HOME" else "ALARM"
            btn.setStyleSheet(f"background:{theme.LEVEL_TINT[level]};border-color:{color};color:{color}"
                              if self.mode == mode else f"color:{theme.MUTED}")

    # ============================================================ MQTT
    def _connect(self):
        self.client = mqtt_compat.new_client(f"gui_{C.HOME_ID}_{random.randint(0, 9999)}")
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = lambda c, u, rc=0: self.bus.connection.emit(False)
        self.client.on_message = self._on_message
        self.client.connect_async(C.BROKER, C.PORT, keepalive=C.KEEPALIVE)
        self.client.loop_start()

    def _on_connect(self, client, userdata, flags, rc):
        if rc == 0:
            client.subscribe([(C.ALL_SENSORS, 1), (C.ALL_ACT_STS, 1), (C.ALARM_TOPIC, 1),
                              (C.MODE_TOPIC, 1), (C.STATUS_TOPIC.format(app="+"), 1)])
        self.bus.connection.emit(rc == 0)

    def _on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        if isinstance(data, dict):
            self.bus.message.emit(msg.topic, data)

    # ============================================================ GUI-thread handlers
    def on_connection(self, ok):
        self._lamp(ok)

    def on_message(self, topic, d):
        if topic == C.ALARM_TOPIC:
            self.add_event(d.get("ts"), d.get("level", "INFO"), d.get("source", ""), d.get("message", ""))
            if d.get("level") == "ALARM":
                QApplication.beep()
            self.refresh_banner()
            return
        if topic == C.MODE_TOPIC:
            self.mode = d.get("mode", "HOME"); self._show_mode(); return
        if "/status/" in topic:
            if d.get("app") in self.status_lbl:
                self._dot(d["app"], theme.OK if d.get("online") else theme.ALARM)
            return
        dev = C.device_from_topic(topic)
        if "/actuators/" in topic:
            if dev in self.relay_lbl:
                self._relay(dev, d.get("state", "?"))
                self.refresh_banner()
            return
        if dev in self.status_lbl:
            self._dot(dev, theme.OK)
        now = "updated " + datetime.datetime.now().strftime("%H:%M:%S")
        if "temperature" in d:
            t, h = float(d["temperature"]), float(d.get("humidity", 0))
            self.t_temp.set(f"{t:.1f}", theme.ALARM if t >= C.TEMP_ALARM else theme.WARN if t >= C.TEMP_AC_ON
                            else theme.TEXT, now)
            self.t_hum.set(f"{h:.0f}", theme.WARN if h >= C.HUM_WARNING else theme.TEXT, now)
        if "gas_ppm" in d:
            g = float(d["gas_ppm"])
            self.t_gas.set(f"{g:.0f}", theme.ALARM if g >= C.GAS_ALARM else theme.WARN if g >= C.GAS_WARNING
                           else theme.TEXT, now)
        if "door" in d:
            n = d.get("events", 0)
            self.t_door.set(d["door"].capitalize(), theme.WARN if d["door"] == "OPEN" else theme.TEXT,
                            f"{n} event{'' if n == 1 else 's'}")
        self.refresh_banner()

    def refresh_banner(self):
        """Banner shows the CURRENT state of the house (relays + latest values),
        with the latest matching message from the alarm list."""
        def num(tile):
            try:
                return float(tile.value.text().split()[0])
            except (ValueError, IndexError):
                return None
        t, g = num(self.t_temp), num(self.t_gas)
        on = lambda r: self.relay_lbl[r].text() == "ON"
        if on("relay_siren") or (t is not None and t >= C.TEMP_ALARM) or (g is not None and g >= C.GAS_ALARM):
            level = "ALARM"
        elif on("relay_ac") or on("relay_vent") or (t is not None and t >= C.TEMP_AC_ON) or \
                (g is not None and g >= C.GAS_WARNING):
            level = "WARNING"
        else:
            self._banner("INFO", "All systems normal")
            return
        self._banner(level, f"{level}: {self.last_event.get(level, 'see the alarm list')}")

    def add_event(self, ts, level, source, message):
        self.last_event[level] = message
        stamp = datetime.datetime.fromtimestamp(ts or datetime.datetime.now().timestamp()).strftime("%d/%m %H:%M:%S")
        self.events.insertRow(0)
        for col, val in enumerate((stamp, level, source, message)):
            it = QTableWidgetItem(str(val)); it.setBackground(QColor(theme.LEVEL_TINT.get(level, theme.SURFACE)))
            if col == 1:
                it.setForeground(QColor(theme.LEVEL.get(level, theme.TEXT)))
            self.events.setItem(0, col, it)
        if self.events.rowCount() > 300:
            self.events.removeRow(300)

    # ============================================================ commands
    def manual_relay(self, name, state):
        self.client.publish(C.cmd_topic(name), json.dumps({"state": state, "reason": "manual (GUI)"}), qos=1)

    def set_mode(self, mode):
        self.client.publish(C.MODE_TOPIC, json.dumps({"mode": mode}), qos=1, retain=True)
        self.mode = mode; self._show_mode()

    # ============================================================ database views
    def _open_db(self):
        if self.db is None and os.path.exists(C.DB_FILE):
            self.db = Database(readonly=True)
        return self.db

    def _load_history(self):
        db = self._open_db()
        if db:
            for ts, level, source, msg in reversed(db.recent_events(100)):
                self.add_event(ts, level, source, msg)
        self.refresh_db_views()

    def refresh_db_views(self):
        self.draw_chart()
        db = self._open_db()
        if not db:
            return
        rows = db.stats()["metrics"]
        self.stats.setRowCount(len(rows))
        for r, (dev, metric, n, mn, avg, mx) in enumerate(rows):
            for c, v in enumerate((dev, metric, n, f"{mn:.1f}", f"{avg:.1f}", f"{mx:.1f}")):
                self.stats.setItem(r, c, QTableWidgetItem(str(v)))

    def draw_chart(self):
        db = self._open_db()
        if not (db and self.fig):
            return
        dev, metric = self.cb_metric.currentText().split("/")
        secs = {"15 min": 900, "1 hour": 3600, "6 hours": 6 * 3600, "24 hours": 86400}[self.cb_range.currentText()]
        rows = db.history(dev, metric, secs)
        self.fig.clear(); ax = self.fig.add_subplot(111); theme.style_chart(self.fig, ax)
        if rows:
            from matplotlib.dates import DateFormatter
            x, y = [datetime.datetime.fromtimestamp(t) for t, _ in rows], [v for _, v in rows]
            ax.plot(x, y, color=theme.ACCENT, linewidth=2)
            ax.fill_between(x, y, min(y), color=theme.ACCENT, alpha=0.12, linewidth=0)
            limits = {"temperature": [(C.TEMP_AC_ON, "AC on"), (C.TEMP_ALARM, "alarm")],
                      "gas_ppm": [(C.GAS_WARNING, "warning"), (C.GAS_ALARM, "alarm")],
                      "humidity": [(C.HUM_WARNING, "warning")]}.get(metric, [])
            for lim, name in limits:
                color = theme.ALARM if name == "alarm" else theme.WARN
                ax.axhline(lim, linestyle=(0, (4, 4)), color=color, linewidth=1)
                ax.text(x[0], lim, f" {name}", va="bottom", fontsize=8, color=color)
            ax.xaxis.set_major_formatter(DateFormatter(time_format(rows[-1][0] - rows[0][0])))
        else:
            ax.text(0.5, 0.5, "No data in this range yet", ha="center", color=theme.MUTED, transform=ax.transAxes)
        ax.set_title(f"{dev}  /  {metric}", loc="left", color=theme.TEXT, fontsize=11, pad=10)
        self.canvas.draw_idle()

    def closeEvent(self, e):
        self.client.loop_stop(); self.client.disconnect()
        super().closeEvent(e)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    theme.apply(app)
    win = SmartHomeGUI(); theme.dark_titlebar(win); win.show()
    sys.exit(app.exec_())
