"""
In-memory MQTT broker + client with the small part of the paho API the
project uses. Lets the whole system (emulators -> data manager -> relays)
run inside one test process, without network and without paho installed.
"""
from types import SimpleNamespace


def topic_matches(sub, topic):
    s, t = sub.split("/"), topic.split("/")
    for i, part in enumerate(s):
        if part == "#":
            return True
        if i >= len(t) or (part != "+" and part != t[i]):
            return False
    return len(s) == len(t)


class FakeBroker:
    def __init__(self):
        self.clients, self.retained, self.log = [], {}, []

    def publish(self, topic, payload, retain):
        if isinstance(payload, str):
            payload = payload.encode()
        self.log.append((topic, payload.decode()))
        if retain:
            self.retained[topic] = payload
        for c in list(self.clients):
            if any(topic_matches(s, topic) for s in c.subs):
                c._deliver(topic, payload, retain=False)


class FakeClient:
    def __init__(self, broker, client_id=""):
        self.broker, self.client_id, self.subs = broker, client_id, set()
        self.on_connect = self.on_message = self.on_disconnect = None

    def username_pw_set(self, *a): pass
    def will_set(self, *a, **k): pass
    def loop_start(self): pass
    def loop_stop(self): pass

    def connect(self, host, port=1883, keepalive=60):
        self.broker.clients.append(self)
        if self.on_connect:
            self.on_connect(self, None, {"session present": 0}, 0)
        return 0
    connect_async = connect

    def disconnect(self):
        if self in self.broker.clients:
            self.broker.clients.remove(self)

    def subscribe(self, topic, qos=0):
        topics = [t for t, _ in topic] if isinstance(topic, list) else [topic]
        for t in topics:
            self.subs.add(t)
            for rt, payload in list(self.broker.retained.items()):
                if topic_matches(t, rt):
                    self._deliver(rt, payload, retain=True)
        return (0, 1)

    def publish(self, topic, payload=None, qos=0, retain=False):
        self.broker.publish(topic, payload or b"", retain)
        return SimpleNamespace(mid=1, wait_for_publish=lambda timeout=None: None)

    def _deliver(self, topic, payload, retain):
        if self.on_message:
            self.on_message(self, None, SimpleNamespace(topic=topic, payload=payload, qos=1, retain=retain))


def install(broker):
    """Route mqtt_compat.new_client() to the fake broker."""
    import mqtt_compat
    mqtt_compat.new_client = lambda client_id, app_name=None, clean_session=True: FakeClient(broker, client_id)
