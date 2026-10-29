@echo off
rem =====================================================================
rem  XiXunYun - one-click start: Web console + daily task scheduler
rem  Opens two visible console windows (no auto-start, no hidden window):
rem    XiXunYun-WebUI      -> http://127.0.0.1:8787/
rem    XiXunYun-Scheduler  -> runs tasks per config\config.json schedule
rem  Usage:  start_all.bat            (default port 8787)
rem          start_all.bat 8888       (custom port)
rem  Stop:   stop_all.bat  (or just close the two windows)
rem =====================================================================
setlocal enabledelayedexpansion
chcp 65001 >nul
cd /d "%~dp0"

set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"
set "HELPER=%~dp0win_service.ps1"

set "PORT=%~1"
if "%PORT%"=="" set "PORT=8787"

echo ============================================
echo   XiXunYun - Web console + scheduler
echo ============================================
echo.

rem ---------- 1. pick a Python 3.10+ interpreter ----------
set "PY="
for %%V in (3.14 3.13 3.12 3.11 3.10) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1
        if not errorlevel 1 set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
    if not errorlevel 1 set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3.10 or newer was not found.
    echo         Download: https://www.python.org/downloads/
    echo         List versions with: py -0p
    pause
    exit /b 1
)
for /f "delims=" %%V in ('%PY% -c "import sys; print(sys.version.split()[0])"') do set "PYVER=%%V"
echo Python  : !PYVER!  ^(!PY!^)

if not exist "config\config.json" (
    echo [ERROR] config\config.json not found.
    echo         Copy config\config.template.json to config\config.json and fill in your account.
    pause
    exit /b 1
)
echo Config  : %CD%\config\config.json
echo Web UI  : http://127.0.0.1:%PORT%/
echo.

rem ---------- 2. dependencies ----------
echo [1/3] Checking dependencies ...
%PY% -c "import curl_cffi, cryptography" >nul 2>&1
if errorlevel 1 (
    %PY% -m pip install -r requirements.txt --quiet --no-input
    if errorlevel 1 (
        echo [WARN] Default index failed, retrying with the Tsinghua mirror ...
        %PY% -m pip install -r requirements.txt --quiet --no-input -i https://pypi.tuna.tsinghua.edu.cn/simple
    )
    %PY% -c "import curl_cffi, cryptography" >nul 2>&1
    if errorlevel 1 (
        echo [ERROR] Dependency installation failed. Run manually:
        echo         %PY% -m pip install -r requirements.txt
        pause
        exit /b 1
    )
)
echo [1/3] OK

rem ---------- 3. web console ----------
echo [2/3] Starting web console ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%HELPER%" -Action isrunning -Kind webui >nul 2>&1
if not errorlevel 1 (
    echo        already running - skipped.
) else (
    powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort %PORT% -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>&1
    if not errorlevel 1 (
        echo        [WARN] port %PORT% is already in use by another program - skipped.
        echo               try: start_all.bat 8888
    ) else (
        start "XiXunYun-WebUI" cmd /k %PY% -X utf8 webui.py --config config\config.json --port %PORT%
        echo        window opened: XiXunYun-WebUI
    )
)

rem ---------- 4. scheduler daemon ----------
echo [3/3] Starting scheduler daemon ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%HELPER%" -Action isrunning -Kind scheduler >nul 2>&1
if not errorlevel 1 (
    echo        already running - skipped.
) else (
    start "XiXunYun-Scheduler" cmd /k %PY% -X utf8 scheduler.py --config config\config.json daemon
    echo        window opened: XiXunYun-Scheduler
)

timeout /t 3 /nobreak >nul
echo.
echo ---- running now ----
powershell -NoProfile -ExecutionPolicy Bypass -File "%HELPER%" -Action status
echo.
echo Web UI  : http://127.0.0.1:%PORT%/   (password: config\config.json -^> webui.password, default "admin")
echo Scheduler: signs at the window time in config\config.json (default 07:00-09:00 / 20:00-22:00)
echo Keep the two windows open. Stop with stop_all.bat or by closing them.
echo.
pause
endlocal
