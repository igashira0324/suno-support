@echo off
setlocal
cd /d "%~dp0"

echo ===================================================
echo ACE-Step 1.5 - Base Model Mode (adding vocals, Lego, Complete)
echo ===================================================

:: Workspace GPU lease, as in run.bat. Exit 3 = busy. SUNO_IGNORE_GPU_LEASE=1 lets a person override.
echo Checking the workspace GPU lease...
python scripts\check_gpu_lease.py
if %errorlevel% equ 3 goto :GpuBusy

if not exist "server\venv" (
    echo [ERROR] Virtual environment not found. Please run run.bat first.
    pause
    exit /b 1
)

if not exist "ace-step\checkpoints\acestep-v15-base" (
    echo [ERROR] Base model not found: ace-step\checkpoints\acestep-v15-base
    echo It is on Hugging Face as ACE-Step/acestep-v15-base. Put its files into that folder.
    pause
    exit /b 1
)

echo [1/2] npm dependencies check...
if not exist "node_modules\concurrently" call npm install

echo [2/2] Starting all services with Base Model...
echo Backend: http://localhost:8100
echo ACESTEP: http://localhost:8101 (Base Model - may take 1-2 min to load)
echo Frontend: http://localhost:3300
echo.

call server\venv\Scripts\activate.bat

call npm run dev:all-base

pause
exit /b 0

:GpuBusy
echo.
echo Not started: the GPU is in use by another job. See above.
pause
exit /b 3
