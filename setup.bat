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
".venv\Scripts\python.exe" scripts\setup_models.py || (pause & exit /b 1)
echo.
".venv\Scripts\python.exe" scripts\setup_hardware.py
echo.
echo Проверяю, всё ли на месте...
".venv\Scripts\python.exe" -m dronedesk --check
echo.
echo Создаю ярлыки на рабочем столе и в меню Пуск...
".venv\Scripts\python.exe" scripts\make_shortcut.py
echo.
echo Готово. Запуск: ярлык DroneDesk на рабочем столе (или run.bat)
echo Для разговоров нужна Ollama с моделью: ollama pull granite4.1:3b  (необязательно)
pause
