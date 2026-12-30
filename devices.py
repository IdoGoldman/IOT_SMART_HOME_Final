"""
Device models used by the emulators. Pure Python (no Qt, no MQTT), so the
same models run in the GUI emulator, in headless mode and in the unit tests.
"""
import math
import random
import time


class DHTSensor:
    """Temperature / humidity with a slow day-like cycle plus noise.
    `heat` adds an offset so the user can force a heat wave from the emulator window."""

    def __init__(self, base_temp=24.0, base_hum=52.0, seed=None):
        self.base_temp, self.base_hum = base_temp, base_hum
        self.heat = 0.0
        self.cooling = False          # AC relay state feeds back into the model
        self.cool_offset = 0.0        # AC cools gradually, not in one jump
        self.rnd = random.Random(seed)
        self.t0 = time.time()

    def read(self, now=None):
        phase = ((now or time.time()) - self.t0) / 180.0
        target = 4.0 if self.cooling else 0.0
        step = 0.25 if self.cooling else 0.06      # AC cools fast, the room warms up slowly
        self.cool_offset += max(-step, min(step, target - self.cool_offset))
        temp = (self.base_temp + 2.5 * math.sin(phase) + self.heat - self.cool_offset
                + self.rnd.uniform(-0.3, 0.3))
        hum = self.base_hum - 6 * math.sin(phase) + self.rnd.uniform(-1.2, 1.2)
        return {"temperature": round(temp, 1), "humidity": round(max(0, min(100, hum)), 1)}


class GasSensor:
    """MQ-2 style gas / smoke sensor in ppm. `leak` (0..1000) simulates a gas leak;
    open ventilation removes 60 % of it."""

    def __init__(self, seed=None):
        self.leak = 0.0
        self.ventilation = False
        self.rnd = random.Random(seed)

    def read(self, now=None):
        clean_air = 80 + self.rnd.uniform(-10, 10)
        leak = self.leak * (0.4 if self.ventilation else 1.0)
        return {"gas_ppm": round(clean_air + leak, 0)}


class DoorSensor:
    """Push-button / reed switch on the entrance door. Each press toggles open/closed."""

    def __init__(self):
        self.is_open = False
        self.events = 0

    def press(self):
        self.is_open = not self.is_open
        self.events += 1
        return self.read()

    def read(self, now=None):
        return {"door": "OPEN" if self.is_open else "CLOSED", "events": self.events}


class Relay:
    """Actuator. Understands {"state":"ON"|"OFF"} and the White-Cubes command
    {"cname":"ONOFF","value":1|0}."""

    def __init__(self):
        self.on = False
        self.switches = 0

    def apply(self, cmd):
        if "state" in cmd:
            new = str(cmd["state"]).upper() == "ON"
        elif cmd.get("cname") == "ONOFF":
            new = bool(int(cmd.get("value", 0)))
        elif cmd.get("cmd") == "toggle":
            new = not self.on
        else:
            return False
        if new != self.on:
            self.switches += 1
        self.on = new
        return True

    def read(self, now=None):
        return {"state": "ON" if self.on else "OFF", "switches": self.switches}


def make_model(kind, seed=None):
    return {"DHT": lambda: DHTSensor(seed=seed), "GAS": lambda: GasSensor(seed=seed),
            "DOOR": DoorSensor, "RELAY": Relay}[kind]()
