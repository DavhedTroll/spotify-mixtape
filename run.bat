@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python 3.10+ is required. Install it from https://python.org and re-run.
  pause
  exit /b 1
)

echo Checking dependencies...
python -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo Failed to install dependencies (see errors above).
  pause
  exit /b 1
)

echo.
echo Starting Mixtape Maker...
python app.py
pause
