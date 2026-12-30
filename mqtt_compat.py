"""
Thin wrapper around paho-mqtt:
  * works with paho-mqtt 1.x and 2.x
  * sets username/password and a Last-Will "offline" status for every app
"""
import json

import config as C

try:
    import paho.mqtt.client as mqtt
except ImportError:        # tests replace new_client() with an in-memory broker
    mqtt = None


def new_client(client_id, app_name=None, clean_session=True):
    if mqtt is None:
        raise ImportError("paho-mqtt is not installed:  pip install paho-mqtt")
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION1, client_id=client_id,
                             clean_session=clean_session)
    else:
        client = mqtt.Client(client_id=client_id, clean_session=clean_session)
    if C.USERNAME:
        client.username_pw_set(C.USERNAME, C.PASSWORD)
    if app_name:
        client.will_set(C.STATUS_TOPIC.format(app=app_name),
                        json.dumps({"app": app_name, "online": False}), qos=1, retain=True)
    return client


def announce_online(client, app_name):
    client.publish(C.STATUS_TOPIC.format(app=app_name),
                   json.dumps({"app": app_name, "online": True}), qos=1, retain=True)
