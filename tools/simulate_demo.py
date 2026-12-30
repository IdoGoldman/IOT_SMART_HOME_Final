"""
Offline demo: simulates one hour of the smart home (no broker needed) and
fills a database with realistic history - handy to show the GUI's charts and
statistics tabs immediately, and to produce charts for the presentation.

Scenario: normal morning -> heat wave (AC switches on) -> gas leak in the
kitchen (ventilation + siren) -> leak fixed -> residents leave (AWAY) ->
door opened = intrusion alarm.

    python tools/simulate_demo.py                 # writes smarthome.db + docs/demo_*.png
    python tools/simulate_demo.py --db other.db
"""
import argparse
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import config as C                     # noqa: E402
from database import Database          # noqa: E402
from devices import DHTSensor, GasSensor, DoorSensor   # noqa: E402
from rules import RuleEngine           # noqa: E402


def simulate(db_path, minutes=60, step=5):
    if os.path.exists(db_path):
        os.remove(db_path)
    db, rules = Database(db_path), RuleEngine()
    dht, gas, door = DHTSensor(seed=3), GasSensor(seed=4), DoorSensor()
    relays = {n: False for n in C.ACTUATORS}
    t_end = time.time()
    t = t_end - minutes * 60
    dht.t0 = t

    def run(actions, ts):
        for a in actions:
            if a[0] == "event":
                db.add_event(a[1], a[2], a[3], ts)
            else:
                relays[a[1]] = a[2] == "ON"
                db.log_actuator(a[1], a[2], a[3], ts)
        dht.cooling, gas.ventilation = relays["relay_ac"], relays["relay_vent"]

    while t < t_end:
        m = (minutes * 60 - (t_end - t)) / 60          # minute of the scenario
        dht.heat = 7.5 * max(0.0, min(1.0, (m - 10) / 4, (32 - m) / 4))   # heat wave ramps up/down
        gas.leak = 900 if 34 <= m < 38 else 350 if 38 <= m < 42 else 0
        for dev, model in (("dht_living", dht), ("gas_kitchen", gas)):
            data = model.read(now=t)
            db.add_reading(dev, data, t)
            run(rules.update(dev, data, now=t), t)
        if abs(m - 50) < step / 120:
            run(rules.set_mode("AWAY"), t)
        if abs(m - 55) < step / 120:
            data = door.press(); db.add_reading("door_entrance", data, t)
            run(rules.update("door_entrance", data, now=t), t)
        t += step
    return db


def charts(db, out_dir):
    import datetime
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    os.makedirs(out_dir, exist_ok=True)
    spec = [("dht_living", "temperature", "Temperature [C]", [(C.TEMP_AC_ON, "AC on"), (C.TEMP_AC_OFF, "AC off")], "#d84315"),
            ("gas_kitchen", "gas_ppm", "Gas [ppm]", [(C.GAS_WARNING, "warning"), (C.GAS_ALARM, "alarm")], "#6a1b9a")]
    fig, axes = plt.subplots(2, 1, figsize=(10, 5.6), sharex=True)
    for ax, (dev, metric, label, lines, color) in zip(axes, spec):
        rows = db.history(dev, metric, 4 * 3600)
        x = [datetime.datetime.fromtimestamp(r[0]) for r in rows]
        ax.plot(x, [r[1] for r in rows], color=color, lw=1.8)
        for y, name in lines:
            ax.axhline(y, ls="--", lw=1, color="#555")
            ax.annotate(name, (x[0], y), fontsize=8, va="bottom")
        ax.set_ylabel(label); ax.grid(alpha=.3)
        for s in ("top", "right"):
            ax.spines[s].set_visible(False)
    acts = db.con.execute("SELECT ts, device, state FROM actuator_log ORDER BY ts").fetchall()
    for ts, dev, state in acts:
        ax_ = axes[0] if dev == "relay_ac" else axes[1]
        on_color = "#c62828" if dev == "relay_siren" else "#2e7d32"
        ax_.axvline(datetime.datetime.fromtimestamp(ts), color=on_color if state == "ON" else "#9e9e9e",
                    lw=1.2, alpha=.8, ls=":" if dev == "relay_siren" else "-")
    axes[0].set_title("Simulated hour - green: AC / ventilation ON, red dotted: siren ON, grey: OFF")
    fig.autofmt_xdate(); fig.tight_layout()
    path = os.path.join(out_dir, "demo_history.png")
    fig.savefig(path, dpi=150)
    print("chart saved:", path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=C.DB_FILE)
    ap.add_argument("--charts", default=os.path.join(ROOT, "docs"))
    a = ap.parse_args()
    db = simulate(a.db)
    s = db.stats(4 * 3600)
    print("events:", s["events"], " relay switches:", s["switches"])
    for ts, level, src, msg in reversed(db.recent_events(30)):
        print(time.strftime("%H:%M:%S", time.localtime(ts)), f"{level:<7}", f"{src:<14}", msg)
    try:
        charts(db, a.charts)
    except ImportError:
        print("matplotlib not installed - charts skipped")
