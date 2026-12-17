@echo off
REM Installation (Windows)
cd /d "%~dp0\.."
py -3 -m venv .venv || python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
echo Installation abgeschlossen. Start: scripts\run.bat   (Demo: scripts\run.bat --simulate)
