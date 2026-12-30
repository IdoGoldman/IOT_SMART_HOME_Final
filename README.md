# IOT_SMART_HOME

Smart-home climate & safety system for the HIT course *IoT software development in a smart-city environment*.

Three kinds of emulated devices talk over MQTT to a data manager that stores everything in SQLite, decides what to do with a rule engine, and drives relays. A PyQt5 dashboard shows live values, Info / Warning / Alarm events, history charts and statistics.

![architecture](docs/architecture.png)

## Components (matching the grading list)

| Requirement | File | What it does |
|---|---|---|
| a. Emulators (3+ types) | `emulator.py`, `devices.py` | DHT (temperature/humidity), GAS (ppm), DOOR (push button / reed), RELAY x3 (AC, ventilation, siren). Window or `--headless`. Relays feed back into sensors (AC cools the room, ventilation lowers gas). |
| b. Data manager | `data_manager.py`, `rules.py` | Subscribes to every sensor and stores each reading. Runs the rules, publishes INFO/WARNING/ALARM to `.../alarms`, switches relays, and warns when a device goes silent. |
| c. Main GUI | `gui.py` | Live tiles, relay panel with manual ON/OFF, HOME/AWAY security mode, alarm window, history chart, 24 h statistics, online/offline list. |
| d. Local DB | `database.py` | SQLite tables `devices`, `readings`, `events`, `actuator_log` (WAL mode, so the GUI reads while the manager writes). |
| Control Center | `control_center.py` | One window that runs the demo: start/stop the system, all 6 emulators with sliders and buttons, one-click scenarios (heat wave, gas leak, burglar, reset), live alarm list. |
| Cloud (optional) | `tb_bridge.py` | Forwards sensors, relays, mode and alarms to a ThingsBoard device (cloud dashboard and history); dashboard switches send RPC `setRelay` back to the relays. |

## Rules

| Condition | Level | Reaction |
|---|---|---|
| Temperature >= 28 C | WARNING | AC relay ON (OFF again at <= 26 C, a 2 C hysteresis) |
| Temperature >= 35 C | ALARM | siren ON (fire risk) |
| Humidity >= 70 % | WARNING | message only |
| Gas >= 300 ppm | WARNING | ventilation ON |
| Gas >= 600 ppm | ALARM | siren ON |
| Gas <= 200 ppm | INFO | ventilation + siren OFF |
| Door opened in AWAY mode | ALARM | siren ON (intrusion) until HOME mode |
| No data for 45 s | WARNING | "device offline?" |

All limits are in `config.py`.

## MQTT topics (`hit_iot/smarthome_<HOME_ID>/...`)

`sensors/<device>` · `actuators/<relay>/cmd` · `actuators/<relay>/sts` (retained) · `alarms` · `system/mode` (retained) · `status/<app>` (retained, Last Will = offline)

## Run

```bash
pip install -r requirements.txt
# set your ID once in config.py (HOME_ID) so your topics are unique on the public broker
python data_manager.py
python emulator.py dht_living        # and gas_kitchen, door_entrance, relay_ac, relay_vent, relay_siren
python gui.py
```

To start everything at once, run `start_all.bat` (Windows) or `./start_all.sh` (Linux/macOS).

**Easiest (Windows):** run `DEMO_START.bat`. It checks the packages, the broker and the unit tests, then opens the **Control Center** (`python control_center.py --autostart`). The Control Center starts the data manager (log in `data_manager.log`) and the dashboard, and holds all 6 emulators in one window. `DEMO_STOP.bat` closes everything.

ThingsBoard (optional): see [Cloud dashboard with ThingsBoard](#cloud-dashboard-with-thingsboard-optional) below.

To fill the database with one simulated hour, so the charts have data straight away, run `python tools/simulate_demo.py`.

## Cloud dashboard with ThingsBoard (optional)

`tb_bridge.py` copies the live state of the house from the MQTT broker to a ThingsBoard device, and lets ThingsBoard switch the relays back (RPC). Nothing else in the system changes: the bridge is just one more MQTT client.

```
local broker --sensors / relays / alarms / mode--> tb_bridge --telemetry--> ThingsBoard (mqtt.thingsboard.cloud or mqtt.eu.thingsboard.cloud)
ThingsBoard  --RPC set_relay_ac / set_relay_vent / set_relay_siren--> tb_bridge --cmd--> relay
```

### 1. Create the device
1. Sign up or log in at [thingsboard.cloud](https://thingsboard.cloud).
2. *Entities > Devices > + Add device*. Name it, for example `Smart Home 0189`, and save.
3. Open the device and click **Copy access token**. The token goes to the clipboard.

### 2. Connect the house
- **With the Control Center:** paste the token into the *Device access token* field and click **Connect ThingsBoard** (or press Enter). The lamp turns green ("Cloud US" or "Cloud EU") and the counter of sent messages starts to grow. The token stays in memory only and is never written to disk, so you can paste a different one any time. The bridge tries the North-America cloud first and then the EU cloud, since a token only works on its own region.
- **Without the Control Center:** put the token alone in a file named `tb_token.txt` next to `tb_bridge.py`, then run `python tb_bridge.py` while the system is running. Set `TB_HOST` to pin one cloud region.

Check it: on the device page, the **Latest telemetry** tab fills with the keys below.

### 3. Telemetry keys sent

| Key | Type | Comes from |
|---|---|---|
| `temperature`, `humidity` | number | DHT emulator |
| `gas_ppm` | number | gas emulator |
| `door_open` | true / false | door emulator |
| `relay_ac`, `relay_vent`, `relay_siren` | true / false | relay status |
| `mode_away` | true / false | HOME / AWAY mode |
| `alarm_level` | 0 INFO, 1 WARNING, 2 ALARM | data manager |
| `alarm_text` | text, e.g. `[ALARM] gas_kitchen: GAS LEAK ...` | data manager |

On connect the bridge also sends the attributes `home_id`, `local_broker` and `devices`.

### 4. Build a dashboard
The dashboard used in the demo is *Smart Home - Final project* (ThingsBoard Cloud EU). To build one: *Dashboards > + Create new dashboard*, add an entity alias for the device, then add widgets with that alias as the data source:
- **Radial gauges** for `temperature` (0–50 °C, amber from 28, red from 35) and `gas_ppm` (0–1000 ppm, amber from 300, red from 600), the same limits as the rules.
- **Time series charts**: one with `temperature` and `humidity`, one with `gas_ppm` alone (so the high gas values don't flatten the temperature line). Realtime, last 30 minutes.
- **Value cards** for `door_open` (Open / Closed) and `mode_away` (AWAY / HOME). They sit apart from the event log because the door sensor reports every 30 s.
- **Time series table** with `alarm_level` (shown as INFO / WARNING / ALARM) and `alarm_text`: the event log.
- **Single Switch** (Control widgets) for each relay:
  - Action on change: **Execute RPC**, method `set_relay_ac` (or `set_relay_vent`, `set_relay_siren`). The switch value (true/false) is sent as the parameter.
  - Initial state: **Get time series**, key `relay_ac` (or `relay_vent`, `relay_siren`).

Turning a switch ON in ThingsBoard sends an RPC to the bridge, which publishes `{"state": "ON"}` to the relay; the relay shows ON in the Control Center and the dashboard. The bridge also accepts the generic form `setRelay {"relay": "relay_ac", "state": "ON"}`.

### 5. Optional: alarms in ThingsBoard
The alarms already come from the data manager (`alarm_text`). To also get ThingsBoard alarms and notifications, add an alarm rule to the device profile, for example `gas_ppm` greater than 600 (create) and less or equal to 200 (clear).

## Tests

```bash
python -m unittest discover -s tests -v
```

The 17 tests cover the rule engine, the device models, the database, the ThingsBoard bridge (including the EU fallback and a refused token) and the theme (palette, visible keyboard focus, event-row colours). There is also an end-to-end run (emulators -> data manager -> relays) through an in-memory broker, so no network is needed.

## Demo script (for the recorded presentation)

1. Start everything. All devices show green in the GUI, and *Info: data manager started* appears.
2. Move the DHT emulator's heat-wave slider up. At 28 C you get a WARNING and the AC relay turns ON, and the temperature then falls (feedback).
3. Move the gas slider to about 800 ppm. You get an ALARM, the ventilation and siren turn ON, and the banner turns red. Move it back to 0 and both relays switch OFF.
4. Click **Away (armed)**, then press the door button. You get an INTRUSION alarm. Click **Home** to reset the siren.
5. Close one emulator window. After about 45 s, a "device offline" WARNING appears.
6. Show the *History charts* and *Statistics* tabs (data from SQLite).
