@echo off
REM Startskript (Windows). Argumente werden an main.py weitergereicht.
cd /d "%~dp0\.."
if exist .venv\Scripts\activate.bat call .venv\Scripts\activate.bat
python main.py %*
