@echo off
chcp 65001 >nul
setlocal enabledelayedexpansion

:: ==============================================================================
::  YuE 2 Studio - Windows launcher
::  Adds AI vocals to an instrumental with the official YuE2 (m-a-p/YuE2-3B).
::  - Backend API : http://localhost:8100  (server\venv)
::  - Frontend UI : http://localhost:3300  (vite)
::  YuE2 and SheetSage2 live in dedicated venvs under yue2\ and are run by the
::  backend as subprocesses. Install them with scripts\setup_yue2.py.
::
::  Keep this file ASCII-only and CRLF (see .gitattributes). cmd.exe re-reads a
::  batch file by byte offset; with UTF-8 multi-byte text it loses its place and
::  executes fragments of lines - even with "chcp 65001" on the second line.
:: ==============================================================================

set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

echo.
echo ==============================================================================
echo   [YuE 2 Studio] Starting up
echo   - 48kHz Stereo / Symbolic Planning (ABC) / SheetSage2 transcription
echo ==============================================================================
echo.

cd /d "%~dp0"

:: 0. Workspace GPU lease (2026-12-06): if remotion's factory is using the GPU, stop here
::    before touching any port. Exit 3 = busy. SUNO_IGNORE_GPU_LEASE=1 lets a person override.
echo [0/5] Checking the workspace GPU lease ...
python scripts\check_gpu_lease.py
if %errorlevel% equ 3 goto :GpuBusy
goto :LeaseOk

:GpuBusy
echo.
echo Not started: the GPU is in use by another job. See above.
pause
exit /b 3

:LeaseOk

:: 1. Stop only the processes listening on the ports we are about to use.
::    Killing every python.exe / node.exe would also take down other projects' servers.
echo [1/5] Releasing ports 8100 / 3300 ...
call :KillPort 8100
call :KillPort 3300
timeout /t 1 /nobreak >nul
goto :AfterKill

:KillPort
set "_YUE2_PORT=%~1"
:: /T also ends a running YuE2 subprocess (a child of the backend), so no orphan keeps holding VRAM.
for /f "tokens=5" %%a in ('netstat -ano ^| findstr /R /C:":%_YUE2_PORT% .*LISTENING"') do (
  echo   - Stopping PID %%a on port %_YUE2_PORT%
  taskkill /F /T /PID %%a >nul 2>&1
)
exit /b 0

:AfterKill

:: 2. Frontend dependencies
echo [2/5] Checking frontend dependencies (node_modules) ...
if not exist "node_modules" (
    echo First run: running npm install ...
    call npm install
)

:: 3. Backend virtual environment
echo [3/5] Checking the backend Python venv (server\venv) ...
if not exist "server\venv" (
    echo Creating the Python virtual environment ...
    python -m venv server\venv
    call server\venv\Scripts\activate.bat
    echo Installing required packages ...
    pip install -r server\requirements.txt
) else (
    call server\venv\Scripts\activate.bat
)

:: 4. YuE2 kit (official models + dedicated venvs)
echo [4/5] Checking the YuE2 kit (yue2\) ...
set "YUE2_MISSING="
if not exist "yue2\.venv-yue2\Scripts\python.exe" set "YUE2_MISSING=1"
if not exist "yue2\models\YuE2-3B\config.json" set "YUE2_MISSING=1"
if not exist "yue2\models\YuE2-Vae\config.json" set "YUE2_MISSING=1"
if defined YUE2_MISSING (
    echo.
    echo   NOTE: YuE2 is not installed. To enable generation, run:
    echo        py -3.12 scripts\setup_yue2.py
    echo      This downloads about 10 GB. The UI shows the same instructions.
    echo.
) else (
    echo   - YuE2-3B / YuE2-Vae : OK
)
if not exist "yue2\models\SheetSage2\infer.py" (
    echo   NOTE: SheetSage2 - instrumental transcription - is not installed:
    echo        py -3.12 scripts\setup_yue2.py --stage sheetsage2
) else (
    echo   - SheetSage2         : OK
)

if not exist "outputs\yue2" mkdir "outputs\yue2"
if not exist "uploads\yue2" mkdir "uploads\yue2"

:: 5. Start the backend and the frontend together
echo [5/5] Starting the backend and the frontend ...
echo   - Backend API : http://localhost:8100
echo   - Frontend UI : http://localhost:3300
echo.

:: Open the browser after a short delay, from a separate minimized window.
start /min cmd /c "timeout /t 4 /nobreak >nul && start http://localhost:3300"

call npm run dev:app

pause
