@echo off
rem Nakladka na MES. Uruchamia sie sama jako administrator (wymaga tego USBPcap).
rem Pierwsze uruchomienie pobiera dodatki do Pythona, wiec zrob je w domu z internetem.
setlocal
cd /d "%~dp0.."

net session >nul 2>&1
if errorlevel 1 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set "ENVDIR=%LOCALAPPDATA%\nakladka-mes"
if exist "%ENVDIR%\gotowe-1" goto start

py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))" 2>nul
if errorlevel 1 (
    echo Potrzebny jest Python 3.11 lub nowszy ze strony python.org.
    pause
    exit /b 1
)
echo Pobieram dodatki, to potrwa minute...
py -3 -m venv "%ENVDIR%" && "%ENVDIR%\Scripts\python.exe" -m pip install -q -r tools\mes_overlay_requirements.txt
if errorlevel 1 (
    echo Nie udalo sie pobrac dodatkow. Sprawdz internet i uruchom ponownie.
    pause
    exit /b 1
)
echo ok> "%ENVDIR%\gotowe-1"

:start
"%ENVDIR%\Scripts\python.exe" tools\mes_overlay.py
if errorlevel 1 pause
