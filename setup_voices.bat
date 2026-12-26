@echo off
setlocal EnableDelayedExpansion
chcp 65001 >nul
cd /d "%~dp0"
echo === Голоса дронов: XTTS-v2 ===
echo.
echo Необязательная часть. Ставит отдельное окружение (.venv-xtts, около 2 ГБ) и модель XTTS-v2 (1,9 ГБ) с huggingface.co/coqui/XTTS-v2.
echo Всё работает на этом компьютере, в сеть ничего не отправляется.
echo.
".venv\Scripts\python.exe" scripts\setup_hardware.py --tier >nul 2>nul
if %errorlevel%==1 (
    echo Этот компьютер на уровне «Лёгкий»: DroneDesk говорит быстрыми голосами Piper и RVC, XTTS ему не нужен.
    set /p ANYWAY=Всё равно поставить XTTS? ^(y/n^): 
    if /i not "!ANYWAY!"=="y" (echo Хорошо, не ставлю. & pause & exit /b 0)
)
echo Лицензия модели: Coqui Public Model License, только некоммерческое использование: https://coqui.ai/cpml.txt
echo Ставя модель, вы соглашаетесь с её условиями. Текст будет в models\xtts\LICENSE.txt
set /p AGREE=Согласны? (y/n):
if /i not "%AGREE%"=="y" (echo Хорошо, не ставлю. DroneDesk работает и без этого. & pause & exit /b 0)
where py >nul 2>nul
if %errorlevel%==0 (set PY=py -3.12) else (set PY=python)
if not exist ".venv-xtts\Scripts\python.exe" (
    %PY% -m venv .venv-xtts || (echo Не найден Python 3.12. & pause & exit /b 1)
)
".venv-xtts\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv-xtts\Scripts\python.exe" -m pip install -r requirements-xtts.txt --extra-index-url https://download.pytorch.org/whl/cpu || (echo Ошибка установки библиотек. & pause & exit /b 1)
".venv-xtts\Scripts\python.exe" -c "from huggingface_hub import hf_hub_download as d; [d('coqui/XTTS-v2', n, local_dir='models/xtts') for n in ('LICENSE.txt','config.json','vocab.json','speakers_xtts.pth','model.pth')]" || (echo Ошибка загрузки модели. & pause & exit /b 1)
echo.
if exist ".venv-rvc\Scripts\python.exe" (
    echo Делаю образцы голосов из моделей RVC...
    ".venv\Scripts\python.exe" scripts\make_voice_refs.py
    echo Заранее озвучиваю частые фразы: это долго, но потом они звучат сразу. Можно прервать и запустить позже.
    ".venv\Scripts\python.exe" scripts\prerender_voices.py
) else (
    echo Нет .venv-rvc: положите образец голоса, 20-30 секунд чистой речи, в models\voices\ИМЯ_ДРОНА\ref.wav
)
echo.
".venv\Scripts\python.exe" scripts\setup_hardware.py
echo.
echo Готово. Трей: Дополнительно, Голос, XTTS-v2.
pause
