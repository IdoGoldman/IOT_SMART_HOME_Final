@echo off
cd /d "%~dp0"
python demo_launcher.py --stop
timeout /t 3
