@echo off
setlocal

:: Force UTF-8 for Python and Windows CMD
chcp 65001 >nul
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

:: Fix distributed training MASTER_ADDR to avoid kubernetes warning
set MASTER_ADDR=127.0.0.1
set MASTER_PORT=2333

cd /d "%~dp0"

:: Workspace GPU lease (2026-12-06): if remotion's factory is using the GPU, stop here
:: before touching any port. Exit 3 = busy. SUNO_IGNORE_GPU_LEASE=1 lets a person override.
echo Checking the workspace GPU lease...
python scripts\check_gpu_lease.py
if %errorlevel% equ 3 goto :GpuBusy

:: Stop only the processes listening on the ports this launcher uses.
:: It used to kill every python.exe / node.exe, which also took down remotion's factory,
:: its lease watcher and other projects' servers.
echo Releasing ports 8100 / 8101 / 3300 / 8080 ...
call :KillPort 8100
call :KillPort 8101
call :KillPort 3300
call :KillPort 8080
timeout /t 2 /nobreak >nul
goto :AfterKill

:KillPort
set "_SUNO_PORT=%~1"
for /f "tokens=5" %%a in ('netstat -ano ^| findstr /R /C:":%_SUNO_PORT% .*LISTENING"') do (
  echo   - Stopping PID %%a on port %_SUNO_PORT%
  taskkill /F /T /PID %%a >nul 2>&1
)
exit /b 0

:GpuBusy
echo.
echo Not started: the GPU is in use by another job. See above.
pause
exit /b 3

:AfterKill

echo [1/4] checking npm dependencies...
if not exist "node_modules" (
    echo Installing npm dependencies...
    call npm install
)

echo [2/4] Installing concurrently for single-window execution...
call npm install concurrently --save-dev

echo [3/4] Checking Backend Environment...
if not exist "server\venv" (
    echo Creating Python virtual environment...
    python -m venv server\venv
)

echo Activate venv and installing requirements including soundfile...
call server\venv\Scripts\activate.bat
pip install -r server\requirements.txt

echo Starting Local LLM Service (Port 8080)...
start "Local LLM Service" "local_llm\start_lfm.bat"

echo [4/4] Starting Suno Architect Suite (Unified Window)...
echo Backend: http://localhost:8100
echo ACESTEP: http://localhost:8101
echo Frontend: http://localhost:3300
echo.

call npm run dev:all

pause
