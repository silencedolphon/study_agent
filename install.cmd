@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\node\node.exe" set "PATH=%~dp0runtime\node;%PATH%"
where node >nul 2>&1
if errorlevel 1 (
    echo Install Node.js 24.9 or later.
    goto :failed
)

set "STUDY_PYTHON=%~dp0runtime\python\python.exe"
if exist "%STUDY_PYTHON%" goto :python_ready
set "STUDY_PYTHON=%~dp0.venv\Scripts\python.exe"
if exist "%STUDY_PYTHON%" goto :python_ready
where py >nul 2>&1
if errorlevel 1 (
    echo Install Python 3.13 with the Python launcher, or download the Windows x64 bundle.
    goto :failed
)
py -3.13 -m venv .venv
if errorlevel 1 goto :failed

:python_ready
"%STUDY_PYTHON%" -E -s -B -m pip --version >nul 2>&1
if errorlevel 1 "%STUDY_PYTHON%" -E -s -B -m ensurepip --upgrade
if errorlevel 1 goto :failed
"%STUDY_PYTHON%" -E -s -B -m pip --isolated install --disable-pip-version-check --no-user -r requirements.txt
if errorlevel 1 goto :failed
"%STUDY_PYTHON%" -E -s -B -X utf8 tools\study_console\install.py
if errorlevel 1 goto :failed
if not defined LOCALAPPDATA set "LOCALAPPDATA=%USERPROFILE%\AppData\Local"
set "KB_HOME=%LOCALAPPDATA%\StudyAgent"
set "EMBED_MODEL_DIR=%KB_HOME%\models\bge-small-zh-v1.5"
"%STUDY_PYTHON%" -E -s -B -X utf8 tools\download_model.py --dir "%EMBED_MODEL_DIR%"
if errorlevel 1 goto :failed
type nul > ".runtime\windows-installed"
if errorlevel 1 goto :failed
echo Study Agent v1.1.0 is ready. Run start.cmd to open http://127.0.0.1:1037/.
pause
exit /b 0
:failed
echo Installation stopped. See the preceding error.
pause
exit /b 1
