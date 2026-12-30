"""
Rule engine of the data manager. Pure logic, no MQTT and no DB, so it is
fully unit-tested (tests/test_rules.py).

update(device, data) returns a list of actions:
    ("event",  level, source, message)       level = INFO | WARNING | ALARM
    ("actuate", relay_name, "ON" | "OFF", reason)
"""
import time

import config as C


class RuleEngine:
    def __init__(self):
        self.mode = "HOME"                  # HOME / AWAY  (set from the GUI)
        self.ac_on = False
        self.temp_alarm = False
        self.hum_warning = False
        self.gas_level = "NORMAL"           # NORMAL / WARNING / ALARM
        self.gas_siren = False              # siren was switched on by a gas alarm
        self.door_alarm = False
        self.door_state = None              # last reported OPEN / CLOSED
        self.last_seen = {}                 # device -> timestamp
        self.offline = set()

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _ev(level, source, msg):
        return ("event", level, source, msg)

    @staticmethod
    def _act(relay, state, reason):
        return ("actuate", relay, state, reason)

    # ------------------------------------------------------------ main entry
    def update(self, device, data, now=None):
        now = now or time.time()
        actions = []
        self.last_seen[device] = now
        if device in self.offline:
            self.offline.discard(device)
            actions.append(self._ev("INFO", device, "Device is back online"))
        if "temperature" in data:
            actions += self._climate(device, float(data["temperature"]), float(data.get("humidity", 0)))
        if "gas_ppm" in data:
            actions += self._gas(device, float(data["gas_ppm"]))
        if "door" in data:
            actions += self._door(device, data["door"])
        return actions

    def set_mode(self, mode):
        mode = mode.upper()
        if mode not in ("HOME", "AWAY") or mode == self.mode:
            return []
        self.mode = mode
        actions = [self._ev("INFO", "system", f"Security mode changed to {mode}")]
        if mode == "HOME" and self.door_alarm:
            self.door_alarm = False
            actions.append(self._act("relay_siren", "OFF", "intrusion alarm reset (HOME mode)"))
        return actions

    def check_offline(self, now=None):
        now = now or time.time()
        actions = []
        for dev, seen in self.last_seen.items():
            period = C.SENSORS.get(dev, {}).get("period", 5)
            limit = max(C.OFFLINE_AFTER, 2.5 * period)
            if now - seen > limit and dev not in self.offline:
                self.offline.add(dev)
                actions.append(self._ev("WARNING", dev, f"No data for {int(now - seen)} s - device offline?"))
        return actions

    # ------------------------------------------------------------ rules
    def _climate(self, dev, t, h):
        out = []
        # AC control with hysteresis
        if not self.ac_on and t >= C.TEMP_AC_ON:
            self.ac_on = True
            out.append(self._ev("WARNING", dev, f"Temperature {t:.1f} C - air conditioner ON"))
            out.append(self._act("relay_ac", "ON", f"temperature {t:.1f} C"))
        elif self.ac_on and t <= C.TEMP_AC_OFF:
            self.ac_on = False
            out.append(self._ev("INFO", dev, f"Temperature {t:.1f} C - air conditioner OFF"))
            out.append(self._act("relay_ac", "OFF", f"temperature {t:.1f} C"))
        # fire-risk alarm
        if not self.temp_alarm and t >= C.TEMP_ALARM:
            self.temp_alarm = True
            out.append(self._ev("ALARM", dev, f"Very high temperature {t:.1f} C - possible fire!"))
            out.append(self._act("relay_siren", "ON", "fire risk"))
        elif self.temp_alarm and t < C.TEMP_ALARM - 2:
            self.temp_alarm = False
            out.append(self._ev("INFO", dev, "Temperature alarm cleared"))
            if self.gas_level != "ALARM" and not self.door_alarm:
                out.append(self._act("relay_siren", "OFF", "temperature alarm cleared"))
        # humidity
        if not self.hum_warning and h >= C.HUM_WARNING:
            self.hum_warning = True
            out.append(self._ev("WARNING", dev, f"Humidity {h:.0f} % - ventilate the room"))
        elif self.hum_warning and h < C.HUM_WARNING - 5:
            self.hum_warning = False
            out.append(self._ev("INFO", dev, "Humidity back to normal"))
        return out

    def _gas(self, dev, ppm):
        out = []
        new = ("ALARM" if ppm >= C.GAS_ALARM else
               "WARNING" if ppm >= C.GAS_WARNING else
               "NORMAL" if ppm <= C.GAS_CLEAR else self.gas_level)    # between CLEAR and WARNING: keep
        if new == self.gas_level:
            return out
        old, self.gas_level = self.gas_level, new
        if new == "WARNING" and old == "ALARM":
            out.append(self._ev("WARNING", dev, f"Gas decreasing ({ppm:.0f} ppm) - ventilation stays ON"))
        elif new == "WARNING":
            out.append(self._ev("WARNING", dev, f"Gas {ppm:.0f} ppm - ventilation ON"))
            if old == "NORMAL":
                out.append(self._act("relay_vent", "ON", f"gas {ppm:.0f} ppm"))
        elif new == "ALARM":
            out.append(self._ev("ALARM", dev, f"GAS LEAK {ppm:.0f} ppm - siren ON, leave the house!"))
            if old == "NORMAL":
                out.append(self._act("relay_vent", "ON", f"gas {ppm:.0f} ppm"))
            out.append(self._act("relay_siren", "ON", "gas leak"))
            self.gas_siren = True
        else:   # back to NORMAL
            out.append(self._ev("INFO", dev, f"Gas level normal ({ppm:.0f} ppm)"))
            out.append(self._act("relay_vent", "OFF", "gas level normal"))
            if self.gas_siren:              # also after ALARM -> WARNING -> NORMAL
                self.gas_siren = False
                if not self.temp_alarm and not self.door_alarm:
                    out.append(self._act("relay_siren", "OFF", "gas level normal"))
        return out

    def _door(self, dev, state):
        out = []
        if state == self.door_state:        # periodic heartbeat, nothing changed
            return out
        self.door_state = state
        if state == "OPEN":
            if self.mode == "AWAY" and not self.door_alarm:
                self.door_alarm = True
                out.append(self._ev("ALARM", dev, "Door opened while nobody is home - INTRUSION!"))
                out.append(self._act("relay_siren", "ON", "intrusion"))
            elif self.mode == "HOME":
                out.append(self._ev("INFO", dev, "Door opened"))
        elif state == "CLOSED" and self.mode == "HOME":
            out.append(self._ev("INFO", dev, "Door closed"))
        return out
