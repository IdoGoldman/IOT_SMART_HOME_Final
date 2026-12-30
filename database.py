"""
Local SQLite database of the smart home.

Tables
  devices       - every sensor / actuator ever seen (name, type, room, last_seen)
  readings      - one row per numeric value (ts, device, metric, value)
  events        - INFO / WARNING / ALARM messages produced by the data manager
  actuator_log  - every relay switch with its reason

The data manager is the only writer; the GUI opens the same file read-only
for history charts and statistics (SQLite handles one writer + many readers).
"""
import sqlite3
import time

import config as C

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices(
    name TEXT PRIMARY KEY, type TEXT, room TEXT, last_seen REAL);
CREATE TABLE IF NOT EXISTS readings(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
    device TEXT NOT NULL, metric TEXT NOT NULL, value REAL NOT NULL);
CREATE INDEX IF NOT EXISTS ix_readings ON readings(device, metric, ts);
CREATE TABLE IF NOT EXISTS events(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
    level TEXT NOT NULL, source TEXT, message TEXT);
CREATE TABLE IF NOT EXISTS actuator_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL,
    device TEXT NOT NULL, state TEXT NOT NULL, reason TEXT);
"""


class Database:
    def __init__(self, path=None, readonly=False):
        self.path = path or C.DB_FILE
        if readonly:
            self.con = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
        else:
            self.con = sqlite3.connect(self.path, check_same_thread=False)
            self.con.executescript(SCHEMA)
            self.con.execute("PRAGMA journal_mode=WAL")   # GUI can read while we write
            self.con.commit()

    # ------------------------------------------------------------ writes
    def touch_device(self, name, ts=None):
        meta = {**C.SENSORS, **C.ACTUATORS}.get(name, {})
        self.con.execute(
            "INSERT INTO devices(name,type,room,last_seen) VALUES(?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET last_seen=excluded.last_seen",
            (name, meta.get("type", "?"), meta.get("room", "?"), ts or time.time()))

    def add_reading(self, device, data, ts=None):
        ts = ts or time.time()
        self.touch_device(device, ts)
        rows = [(ts, device, k, float(v)) for k, v in data.items()
                if isinstance(v, (int, float)) and not isinstance(v, bool) and k not in ("ts", "events")]
        if "door" in data:                                   # store door as 1 = open, 0 = closed
            rows.append((ts, device, "door_open", 1.0 if data["door"] == "OPEN" else 0.0))
        self.con.executemany("INSERT INTO readings(ts,device,metric,value) VALUES(?,?,?,?)", rows)
        self.con.commit()
        return len(rows)

    def add_event(self, level, source, message, ts=None):
        self.con.execute("INSERT INTO events(ts,level,source,message) VALUES(?,?,?,?)",
                         (ts or time.time(), level, source, message))
        self.con.commit()

    def log_actuator(self, device, state, reason, ts=None):
        self.touch_device(device, ts)
        self.con.execute("INSERT INTO actuator_log(ts,device,state,reason) VALUES(?,?,?,?)",
                         (ts or time.time(), device, state, reason))
        self.con.commit()

    # ------------------------------------------------------------ reads
    def history(self, device, metric, since_sec=3600):
        cur = self.con.execute(
            "SELECT ts, value FROM readings WHERE device=? AND metric=? AND ts>=? ORDER BY ts",
            (device, metric, time.time() - since_sec))
        return cur.fetchall()

    def recent_events(self, limit=50):
        return self.con.execute(
            "SELECT ts, level, source, message FROM events ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def stats(self, since_sec=24 * 3600):
        """min / avg / max per device+metric and event counts, for the GUI statistics tab."""
        t = time.time() - since_sec
        metrics = self.con.execute(
            "SELECT device, metric, COUNT(*), MIN(value), AVG(value), MAX(value) FROM readings "
            "WHERE ts>=? GROUP BY device, metric ORDER BY device, metric", (t,)).fetchall()
        events = dict(self.con.execute(
            "SELECT level, COUNT(*) FROM events WHERE ts>=? GROUP BY level", (t,)).fetchall())
        switches = self.con.execute(
            "SELECT device, COUNT(*) FROM actuator_log WHERE ts>=? GROUP BY device", (t,)).fetchall()
        return {"metrics": metrics, "events": events, "switches": switches}

    def close(self):
        self.con.close()
