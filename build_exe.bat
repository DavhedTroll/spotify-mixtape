@echo off
rem Build SpotifyMixtape.exe (one-file, windowed) with PyInstaller.
rem defaults.json is generated locally from config.json and is gitignored —
rem it is bundled into the exe so the app starts pre-configured.
setlocal
cd /d "%~dp0"

set "PY=C:\Users\Davhed\AppData\Local\Programs\Python\Python311\python.exe"
if not exist "%PY%" set "PY=python"

rem Generate defaults.json from config.json if missing
if not exist defaults.json if exist config.json (
    "%PY%" -c "import json;c=json.load(open('config.json',encoding='utf-8'));json.dump({k:c[k] for k in ('client_id','client_secret') if c.get(k)},open('defaults.json','w',encoding='utf-8'))"
)

set "EXTRA_DATA="
if exist defaults.json set "EXTRA_DATA=--add-data defaults.json;."

"%PY%" -m PyInstaller --noconfirm --clean --onefile --name SpotifyMixtape ^
    --add-data static;static %EXTRA_DATA% ^
    --collect-all yt_dlp --collect-all mutagen --collect-all imageio_ffmpeg ^
    --hidden-import yt_dlp.compat._legacy ^
    app.py

if errorlevel 1 (
    echo BUILD FAILED
    exit /b 1
)
echo.
echo Build OK: dist\SpotifyMixtape.exe
endlocal
