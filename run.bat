@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo DroneDesk ещё не установлен. Сначала запустите setup.bat.
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0start_dronedesk.pyw"
