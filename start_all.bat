@echo off
REM IOT_SMART_HOME - start every part of the system (Windows)
start "data manager" cmd /k python data_manager.py
timeout /t 2 >nul
for %%d in (dht_living gas_kitchen door_entrance relay_ac relay_vent relay_siren) do start "%%d" python emulator.py %%d
timeout /t 2 >nul
start "GUI" python gui.py
