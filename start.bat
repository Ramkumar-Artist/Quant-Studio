@echo off
REM ---------------------------------------------------------------
REM  Quant Studio - one-click launcher for Windows
REM  First run: creates .venv and installs dependencies.
REM  Later runs: just starts the app.
REM  Extra args are passed to app.py  (e.g. start.bat --port 8000)
REM ---------------------------------------------------------------
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [setup] Creating virtual environment in .venv ...
    python -m venv .venv || goto :error
    call ".venv\Scripts\activate.bat"
    python -m pip install --upgrade pip

    where nvidia-smi >nul 2>nul
    if not errorlevel 1 (
        echo [setup] NVIDIA GPU detected - installing CUDA build of PyTorch ...
        pip install torch --index-url https://download.pytorch.org/whl/cu126 || goto :error
    ) else (
        echo [setup] No NVIDIA GPU found - installing CPU build of PyTorch ...
        pip install torch --index-url https://download.pytorch.org/whl/cpu || goto :error
    )
    pip install -r requirements.txt || goto :error
) else (
    call ".venv\Scripts\activate.bat"
)

python app.py %*
goto :eof

:error
echo.
echo [setup] Something went wrong. Delete the .venv folder and try again.
pause
