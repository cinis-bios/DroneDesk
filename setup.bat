@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Установка DroneDesk ===
echo.
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3.12) else (set PY=python)
if not exist ".venv\Scripts\python.exe" (
    echo Создаю окружение Python...
    %PY% -m venv .venv || (echo Не найден Python 3.12. Установите его с python.org и запустите снова. & pause & exit /b 1)
)
echo Устанавливаю библиотеки (один раз, несколько минут)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo Ошибка установки библиотек. & pause & exit /b 1)
echo.
rem The characters (art by MegBanned) come with the full download. Pictures that are already installed are left alone.
if exist "artwork\avatar" robocopy "artwork\avatar" "%APPDATA%\NORI2\avatar" /E /XC /XN /XO /NJH /NJS /NFL /NDL /NP >nul
rem The models are chosen in the welcome window at the first start (only what this user and this PC need).
rem For a console install without questions: .venv\Scripts\python.exe scripts\setup_models.py --stt qwen|gigaam|both
echo.
".venv\Scripts\python.exe" scripts\setup_hardware.py
echo.
echo.
echo Создаю ярлыки на рабочем столе и в меню Пуск...
".venv\Scripts\python.exe" scripts\make_shortcut.py
echo.
echo Готово. Сейчас откроется DroneDesk: пара вопросов, и он скачает только то, что нужно вам и этому компьютеру.
echo Потом запуск: ярлык DroneDesk на рабочем столе (или run.bat)
start "" ".venv\Scripts\pythonw.exe" start_dronedesk.pyw
pause
