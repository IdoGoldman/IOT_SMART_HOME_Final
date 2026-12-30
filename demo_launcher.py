"""
One-click demo launcher for the recorded presentation (Windows).

    python demo_launcher.py          # check setup, then start everything with tidy windows
    python demo_launcher.py --check  # only check the setup
    python demo_launcher.py --stop   # close everything this launcher started

Opens the Control Center (right half of the screen: all 6 emulators, demo
scenario buttons, ThingsBoard), which starts the data manager (no window,
log in data_manager.log) and the main dashboard (left half of the screen).
"""
import importlib
import os
import socket
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
os.chdir(HERE)
sys.path.insert(0, HERE)
PIDS = os.path.join(HERE, ".demo_pids")
PY = sys.executable
PYW = PY.replace("python.exe", "pythonw.exe") if os.path.exists(PY.replace("python.exe", "pythonw.exe")) else PY
ORDER = ["dht_living", "gas_kitchen", "door_entrance", "relay_ac", "relay_vent", "relay_siren"]


def check():
    ok = True
    print(f"Python {sys.version.split()[0]}  ({PY})")
    missing = []
    for mod, pkg in [("paho.mqtt.client", "paho-mqtt"), ("PyQt5.QtWidgets", "PyQt5"), ("matplotlib", "matplotlib")]:
        try:
            importlib.import_module(mod)
            print(f"  [ok] {pkg}")
        except ImportError:
            missing.append(pkg)
            print(f"  [missing] {pkg}")
    if missing:
        print("Installing missing packages ...")
        r = subprocess.run([PY, "-m", "pip", "install", "-r", "requirements.txt"])
        ok = ok and r.returncode == 0
    import config as C
    try:
        socket.create_connection((C.BROKER, C.PORT), timeout=5).close()
        print(f"  [ok] broker {C.BROKER}:{C.PORT} reachable")
    except OSError as e:
        print(f"  [FAIL] broker {C.BROKER}:{C.PORT} not reachable: {e}")
        ok = False
    r = subprocess.run([PY, "-m", "unittest", "discover", "-s", "tests", "-q"], capture_output=True, text=True)
    last = (r.stderr.strip().splitlines() or ["?"])[-1]
    print(f"  [{'ok' if r.returncode == 0 else 'FAIL'}] unit tests: {last}")
    ok = ok and r.returncode == 0
    print("SETUP OK" if ok else "SETUP HAS PROBLEMS (see above)")
    return ok


def stop():
    if not os.path.exists(PIDS):
        print("nothing to stop"); return
    for pid in open(PIDS).read().split():
        subprocess.run(["taskkill", "/PID", pid, "/T", "/F"], capture_output=True)
    os.remove(PIDS)
    print("stopped")


def start():
    stop()
    err = open(os.path.join(HERE, "control_center.log"), "w")      # errors, if any, end up here
    p = subprocess.Popen([PYW, "control_center.py", "--autostart"], stdout=err, stderr=subprocess.STDOUT)
    open(PIDS, "w").write(str(p.pid))
    print("started: Control Center (it starts the data manager and the dashboard)")


if __name__ == "__main__":
    if "--stop" in sys.argv:
        stop()
    elif "--check" in sys.argv:
        check()
    else:
        if check():
            start()
        else:
            print("Fix the problems above first.")
