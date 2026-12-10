@echo off
setlocal
cd /d "%~dp0"
if exist "runtime\node\node.exe" set "PATH=%~dp0runtime\node;%PATH%"
set "STUDY_PYTHON=%~dp0runtime\python\python.exe"
if exist "%STUDY_PYTHON%" (
    if not exist ".runtime\windows-installed" goto :install_first
) else (
    set "STUDY_PYTHON=%~dp0.venv\Scripts\python.exe"
    if not exist "%~dp0.venv\Scripts\python.exe" goto :install_first
)
"%STUDY_PYTHON%" -E -s -B -X utf8 run.py %*
if not errorlevel 1 exit /b 0
pause
exit /b 1

:install_first
echo Run install.cmd before starting Study Agent.
pause
exit /b 1
