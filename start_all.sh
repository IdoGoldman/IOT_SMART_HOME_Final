#!/usr/bin/env bash
# IOT_SMART_HOME - start every part of the system (Linux / macOS)
cd "$(dirname "$0")"
python3 data_manager.py & sleep 2
for d in dht_living gas_kitchen door_entrance relay_ac relay_vent relay_siren; do python3 emulator.py "$d" & done
sleep 2
python3 gui.py
kill $(jobs -p) 2>/dev/null
