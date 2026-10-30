@echo off
REM ---------------------------------------------------------------
REM  Quant Studio - Windows launcher
REM  Uses the app's own portable Python in runtime\python - nothing
REM  needs to be installed on the machine. First run downloads it
REM  (or takes it from wheelhouse\ for offline installs), then
REM  launcher.py checks the system and installs the dependencies.
REM
REM    start.bat                 open the app
REM    start.bat --browser       open in the web browser
REM    start.bat --reset-python  delete runtime\ and set up again
REM ---------------------------------------------------------------
cd /d "%~dp0"
title Quant Studio

if /i "%~1"=="--reset-python" (
    echo [setup] Removing runtime\ ...
    rmdir /s /q runtime 2>nul
    shift
)

if not exist "runtime\python\python.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "tools\bootstrap.ps1"
    if errorlevel 1 goto :error
)

"runtime\python\python.exe" launcher.py %*
if errorlevel 1 goto :error
goto :eof

:error
echo.
echo  Quant Studio stopped with an error - see the messages above and data\launcher.log
pause
