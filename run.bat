@echo off
setlocal
cd /d "%~dp0"

rem Pick a Python that actually has pip. On some machines the first "python"
rem on PATH is an embedded interpreter (e.g. Inkscape's) without pip, so
rem prefer the "py" launcher and fall back to plain "python".
set "PYCMD="
where py >nul 2>nul && if not errorlevel 1 set "PYCMD=py -3"
if not defined PYCMD (
  where python >nul 2>nul && if not errorlevel 1 set "PYCMD=python"
)
if not defined PYCMD (
  echo Python 3.10+ is required. Install it from https://python.org and re-run.
  pause
  exit /b 1
)

echo Checking dependencies...
%PYCMD% -m pip install --quiet -r requirements.txt
if errorlevel 1 (
  echo Failed to install dependencies (see errors above).
  pause
  exit /b 1
)

echo.
echo Starting Mixtape Maker...
%PYCMD% app.py
pause