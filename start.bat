@echo off
REM ---------------------------------------------------------------
REM  Quant Studio - Windows launcher
REM  Finds a suitable Python and runs launcher.py, which checks the
REM  system, installs dependencies on the first run and opens the app.
REM  Extra args are passed through  (e.g. start.bat --browser)
REM ---------------------------------------------------------------
cd /d "%~dp0"
title Quant Studio

REM Already installed: use the app's own Python (works fully offline)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" launcher.py %*
    goto :end
)

REM First run: pick Python 3.12 / 3.13 / 3.11 / 3.10 (best PyTorch support)
set "PY="
for %%V in (3.12 3.13 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if (3,10) <= sys.version_info[:2] <= (3,13) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo.
    echo  Python 3.10 - 3.13 was not found.
    echo  Install Python 3.12 from https://www.python.org/downloads/  ^(tick "Add python.exe to PATH"^)
    echo  then run start.bat again.
    echo.
    pause
    goto :eof
)
%PY% launcher.py %*

:end
if errorlevel 1 (
    echo.
    echo  Quant Studio exited with an error - see data\launcher.log
    pause
)
