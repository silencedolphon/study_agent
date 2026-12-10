@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.13 for Windows with the Python launcher.
    goto :failed
)
where node >nul 2>&1
if errorlevel 1 (
    echo Install Node.js 24.9 or later.
    goto :failed
)
if not exist ".venv\Scripts\python.exe" py -3.13 -m venv .venv
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :failed
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "tools\study_console\install.ps1"
if errorlevel 1 goto :failed
if not defined LOCALAPPDATA set "LOCALAPPDATA=%USERPROFILE%\AppData\Local"
set "KB_HOME=%LOCALAPPDATA%\StudyAgent"
set "EMBED_MODEL_DIR=%KB_HOME%\models\bge-small-zh-v1.5"
".venv\Scripts\python.exe" -B -X utf8 tools\download_model.py --dir "%EMBED_MODEL_DIR%"
if errorlevel 1 goto :failed
echo Study Agent v1.0 is ready. Run start.cmd to open http://127.0.0.1:1037/.
pause
exit /b 0
:failed
echo Installation stopped. See the preceding error.
pause
exit /b 1
