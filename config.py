"""
IOT_SMART_HOME - central configuration.
Every app (emulators, data manager, GUI) imports this file, so broker,
topics and thresholds are changed in one place only.
"""
import os

# ---------------------------------------------------------------- broker
HOME_ID = os.environ.get("HOME_ID", "0189")      # last 4 digits of my ID (keeps topics unique)
BROKER = os.environ.get("MQTT_BROKER", "broker.hivemq.com")
PORT = int(os.environ.get("MQTT_PORT", "1883"))
USERNAME = os.environ.get("MQTT_USER", "")
PASSWORD = os.environ.get("MQTT_PASS", "")
KEEPALIVE = 60

# ---------------------------------------------------------------- topics
ROOT = f"hit_iot/smarthome_{HOME_ID}"
SENSOR_TOPIC = ROOT + "/sensors/{device}"           # emulator -> data manager / GUI
ACT_CMD_TOPIC = ROOT + "/actuators/{device}/cmd"   # data manager / GUI -> relay
ACT_STS_TOPIC = ROOT + "/actuators/{device}/sts"   # relay -> everybody (retained)
ALARM_TOPIC = ROOT + "/alarms"                     # data manager -> GUI
MODE_TOPIC = ROOT + "/system/mode"                 # GUI -> data manager (retained: HOME / AWAY)
STATUS_TOPIC = ROOT + "/status/{app}"              # online/offline (Last Will)
ALL_SENSORS = ROOT + "/sensors/+"
ALL_ACT_STS = ROOT + "/actuators/+/sts"

# ---------------------------------------------------------------- devices
SENSORS = {
    "dht_living": {"type": "DHT", "room": "Living room", "period": 5},
    "gas_kitchen": {"type": "GAS", "room": "Kitchen", "period": 4},
    "door_entrance": {"type": "DOOR", "room": "Entrance", "period": 30},   # + event on every press
}
ACTUATORS = {
    "relay_ac": {"type": "RELAY", "room": "Living room", "label": "Air conditioner"},
    "relay_vent": {"type": "RELAY", "room": "Kitchen", "label": "Ventilation / gas valve"},
    "relay_siren": {"type": "RELAY", "room": "Entrance", "label": "Siren"},
}

# ---------------------------------------------------------------- rules
TEMP_AC_ON = 28.0        # C  -> WARNING + AC on
TEMP_AC_OFF = 26.0       # C  -> AC off (hysteresis 2 C)
TEMP_ALARM = 35.0        # C  -> ALARM (fire risk)
HUM_WARNING = 70.0       # %  -> WARNING (mould risk)
GAS_WARNING = 300.0      # ppm -> WARNING + ventilation on
GAS_ALARM = 600.0        # ppm -> ALARM + siren
GAS_CLEAR = 200.0        # ppm -> back to normal, ventilation + siren off
OFFLINE_AFTER = 45       # s without data -> WARNING "device offline"

# ---------------------------------------------------------------- storage
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_FILE = os.environ.get("SMARTHOME_DB", os.path.join(BASE_DIR, "smarthome.db"))


def sensor_topic(device):
    return SENSOR_TOPIC.format(device=device)


def cmd_topic(device):
    return ACT_CMD_TOPIC.format(device=device)


def sts_topic(device):
    return ACT_STS_TOPIC.format(device=device)


def device_from_topic(topic):
    """hit_iot/smarthome_0000/sensors/dht_living -> dht_living"""
    parts = topic.split("/")
    return parts[3] if len(parts) > 3 else parts[-1]
