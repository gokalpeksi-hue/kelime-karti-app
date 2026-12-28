@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if not exist .venv\Scripts\python.exe (
  echo Python 3.10 veya ustu gerekli: https://www.python.org/downloads/
  pause
  exit /b 1
)
.venv\Scripts\python -m pip install -q -U --disable-pip-version-check -r requirements.txt
.venv\Scripts\python sunucu.py --telefon %*
pause
