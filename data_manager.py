"""
IOT_SMART_HOME - Data Manager (the "brain", no GUI)

  * subscribes to all sensor topics, actuator status and the security mode
  * stores every reading in the local SQLite DB (database.py)
  * runs the rule engine (rules.py) on every message
  * publishes INFO / WARNING / ALARM messages to the alarms topic
  * sends ON/OFF commands to the relays
  * watchdog: warns when a sensor stops sending

    python data_manager.py
"""
import json
import logging
import random
import threading
import time

import config as C
import mqtt_compat
from database import Database
from rules import RuleEngine

log = logging.getLogger("manager")
APP = "data_manager"


class DataManager:
    def __init__(self, db=None):
        self.db = db or Database()
        self.rules = RuleEngine()
        self.relay_state = {}
        self.lock = threading.RLock()      # paho thread + watchdog thread both use rules/db
        self.client = mqtt_compat.new_client(f"dm_{C.HOME_ID}_{random.randint(0, 9999)}", APP)
        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message
        self.running = False

    # ------------------------------------------------------------ MQTT
    def on_connect(self, client, userdata, flags, rc):
        if rc != 0:
            log.error("broker refused connection rc=%s", rc)
            return
        client.subscribe([(C.ALL_SENSORS, 1), (C.ALL_ACT_STS, 1), (C.MODE_TOPIC, 1)])
        mqtt_compat.announce_online(client, APP)
        self.emit("INFO", "system", "Data manager started")
        log.info("connected to %s:%s", C.BROKER, C.PORT)

    def on_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            log.warning("non-JSON payload on %s ignored", msg.topic)
            return
        with self.lock:
            if msg.topic == C.MODE_TOPIC:
                self.execute(self.rules.set_mode(str(data.get("mode", "HOME"))))
                return
            device = C.device_from_topic(msg.topic)
            if "/actuators/" in msg.topic:
                self.relay_state[device] = data.get("state")
                return
            self.db.add_reading(device, data)
            self.execute(self.rules.update(device, data))

    # ------------------------------------------------------------ actions
    def execute(self, actions):
        for act in actions:
            if act[0] == "event":
                _, level, source, message = act
                self.emit(level, source, message)
            elif act[0] == "actuate":
                _, relay, state, reason = act
                self.client.publish(C.cmd_topic(relay), json.dumps({"state": state, "reason": reason}), qos=1)
                self.db.log_actuator(relay, state, reason)
                log.info("relay %s -> %s (%s)", relay, state, reason)

    def emit(self, level, source, message):
        self.db.add_event(level, source, message)
        payload = {"level": level, "source": source, "message": message, "ts": round(time.time(), 1)}
        self.client.publish(C.ALARM_TOPIC, json.dumps(payload), qos=1)
        log.log(logging.WARNING if level != "INFO" else logging.INFO, "[%s] %s: %s", level, source, message)

    def watchdog(self):
        while self.running:
            time.sleep(5)
            with self.lock:
                self.execute(self.rules.check_offline())

    # ------------------------------------------------------------ run
    def run(self):
        self.running = True
        threading.Thread(target=self.watchdog, daemon=True).start()
        self.client.connect(C.BROKER, C.PORT, keepalive=C.KEEPALIVE)
        try:
            self.client.loop_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.running = False
            self.client.disconnect()
            self.db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s",
                        datefmt="%H:%M:%S")
    DataManager().run()
