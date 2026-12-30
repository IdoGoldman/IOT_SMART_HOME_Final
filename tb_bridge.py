"""
IOT_SMART_HOME - optional ThingsBoard cloud bridge

Copies the live state of the house from the local MQTT broker to a
ThingsBoard device (cloud dashboard + cloud history), and lets the cloud
switch the relays back through RPC.

    local broker  --sensors / relays / alarms / mode-->  tb_bridge  --telemetry-->  ThingsBoard
    ThingsBoard   --RPC set_relay_ac true / setRelay {"relay": ..., "state": "ON"}-->  tb_bridge  --cmd-->  relay

The Control Center (control_center.py) starts it from a button: the device
access token is typed into its token field and is never written to disk.
Stand-alone, the token comes from a tb_token.txt you create yourself:
    python tb_bridge.py                 # runs until Ctrl+C
The North-America cloud is tried first, then the EU cloud (set TB_HOST to pin one).
"""
import json
import logging
import os
import random
import threading
import time

import config as C
import mqtt_compat

log = logging.getLogger("tb_bridge")
TB_HOSTS = [os.environ["TB_HOST"]] if os.environ.get("TB_HOST") else \
    ["mqtt.thingsboard.cloud", "mqtt.eu.thingsboard.cloud"]      # a token only works on its own region
TB_PORT = int(os.environ.get("TB_PORT", "1883"))
TOKEN_FILE = os.path.join(C.BASE_DIR, "tb_token.txt")
LEVEL_CODE = {"INFO": 0, "WARNING": 1, "ALARM": 2}


def flatten(device, data):
    """Local MQTT message -> flat ThingsBoard telemetry keys."""
    out = {}
    if "temperature" in data:
        out["temperature"] = data["temperature"]
        out["humidity"] = data.get("humidity")
    if "gas_ppm" in data:
        out["gas_ppm"] = data["gas_ppm"]
    if "door" in data:
        out["door_open"] = data["door"] == "OPEN"
    if device in C.ACTUATORS and "state" in data:
        out[device] = data["state"] == "ON"
    return out


def read_token():
    try:
        return open(TOKEN_FILE, encoding="utf-8").read().strip() or None
    except OSError:
        return None


class TBBridge:
    def __init__(self, token, on_status=None):
        self.token = token
        self.on_status = on_status or (lambda ok, text: None)
        self.sent = 0
        self.cloud_ok = False
        self.host_index = 0
        self.refused = False         # True once every cloud region rejected the token
        self.local = mqtt_compat.new_client(f"tbbridge_{C.HOME_ID}_{random.randint(0, 9999)}", "tb_bridge")
        self.local.on_connect = self._local_connect
        self.local.on_message = self._local_message
        self.cloud = mqtt_compat.new_client(f"smarthome_{C.HOME_ID}_{random.randint(0, 9999)}")
        self.cloud.username_pw_set(token)          # ThingsBoard: access token as MQTT username
        self.cloud.on_connect = self._cloud_connect
        self.cloud.on_disconnect = self._cloud_disconnect
        self.cloud.on_message = self._cloud_message
        self.lock = threading.Lock()

    @property
    def host(self):
        return TB_HOSTS[self.host_index]

    # ------------------------------------------------------------ lifecycle
    def start(self):
        self.cloud.connect_async(self.host, TB_PORT, keepalive=60)
        self.cloud.loop_start()
        self.local.connect_async(C.BROKER, C.PORT, keepalive=C.KEEPALIVE)
        self.local.loop_start()

    def stop(self):
        for c in (self.local, self.cloud):
            try:
                c.loop_stop(); c.disconnect()
            except Exception:
                pass
        self._status(False, "stopped")

    def _status(self, ok, text):
        self.cloud_ok = ok
        self.on_status(ok, text)

    # ------------------------------------------------------------ ThingsBoard side
    def _cloud_connect(self, client, userdata, flags, rc):
        if rc != 0:
            if self.host_index + 1 < len(TB_HOSTS):     # token may belong to the other cloud region
                self.host_index += 1
                self._status(False, f"trying {self.host} ...")
                client.connect_async(self.host, TB_PORT, keepalive=60)   # paho's loop reconnects there
                return
            self.refused = True
            client.disconnect()                          # stop retrying a bad token
            self._status(False, "ThingsBoard refused the token")
            return
        client.subscribe("v1/devices/me/rpc/request/+", 1)
        client.publish("v1/devices/me/attributes", json.dumps({
            "home_id": C.HOME_ID, "local_broker": f"{C.BROKER}:{C.PORT}",
            "devices": ", ".join(list(C.SENSORS) + list(C.ACTUATORS))}), qos=1)
        self._status(True, f"connected to {self.host}")
        log.info("connected to ThingsBoard %s", self.host)

    def _cloud_disconnect(self, client, userdata, rc=0):
        if self.cloud_ok:                                # a refusal is followed by a disconnect: keep its message
            self._status(False, "ThingsBoard disconnected")

    def _cloud_message(self, client, userdata, msg):
        """RPC from a dashboard switch: setRelay {"relay": "relay_ac", "state": "ON"|true}."""
        req_id = msg.topic.rsplit("/", 1)[-1]
        try:
            req = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        method, params = req.get("method"), req.get("params")
        result = {"ok": False}
        relay, st = None, None
        if method == "setRelay" and isinstance(params, dict):
            relay, st = params.get("relay"), params.get("state")
        elif method and method.startswith("set_"):               # dashboard switch: set_relay_ac (true/false)
            relay, st = method[4:], params
        if relay in C.ACTUATORS:
            state = "ON" if st in (True, "ON", "on", 1, "true") else "OFF"
            self.local.publish(C.cmd_topic(relay),
                               json.dumps({"state": state, "reason": "ThingsBoard dashboard"}), qos=1)
            result = {"ok": True, "relay": relay, "state": state}
            log.info("RPC %s -> %s %s", method, relay, state)
        elif method in ("getRelay", "getValue"):
            result = {"ok": True}
        client.publish(f"v1/devices/me/rpc/response/{req_id}", json.dumps(result), qos=1)

    def send(self, values):
        if not values or not self.cloud_ok:
            return
        with self.lock:
            self.cloud.publish("v1/devices/me/telemetry", json.dumps(values), qos=1)
            self.sent += 1

    # ------------------------------------------------------------ local broker side
    def _local_connect(self, client, userdata, flags, rc):
        if rc == 0:
            client.subscribe([(C.ALL_SENSORS, 1), (C.ALL_ACT_STS, 1), (C.ALARM_TOPIC, 1), (C.MODE_TOPIC, 1)])
            mqtt_compat.announce_online(client, "tb_bridge")

    def _local_message(self, client, userdata, msg):
        try:
            data = json.loads(msg.payload.decode("utf-8", "ignore"))
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        if msg.topic == C.ALARM_TOPIC:
            self.send({"alarm_level": LEVEL_CODE.get(data.get("level"), 0),
                       "alarm_text": f"[{data.get('level')}] {data.get('source')}: {data.get('message')}"})
        elif msg.topic == C.MODE_TOPIC:
            self.send({"mode_away": data.get("mode") == "AWAY"})
        else:
            self.send(flatten(C.device_from_topic(msg.topic), data))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
    tok = read_token()
    if not tok:
        raise SystemExit("No tb_token.txt - create it with the device access token, "
                         "or use the token field in control_center.py.")
    b = TBBridge(tok, on_status=lambda ok, t: log.info("status: %s", t))
    b.start()
    try:
        while True:
            time.sleep(10)
            log.info("telemetry messages sent: %d", b.sent)
    except KeyboardInterrupt:
        b.stop()
