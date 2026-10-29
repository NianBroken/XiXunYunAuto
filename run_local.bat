@echo off
rem =====================================================================
rem  XiXunYun auto sign-in - manual local run (Windows)
rem  Uses config\config.json (default sign type = "up"/morning).
rem  For scheduled runs use scheduler.py (see README: daemon / cron).
rem =====================================================================
chcp 65001 >nul
setlocal enabledelayedexpansion
cd /d "%~dp0"

rem Force UTF-8 I/O so Chinese output and requirement parsing never fall back to GBK.
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PIP_DISABLE_PIP_VERSION_CHECK=1"

echo ============================================
echo   XiXunYun Auto Sign-in (local run)
echo ============================================
echo.

rem ---------- 1. Pick a Python 3.10+ interpreter ----------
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
    echo         Installed "python" may be an old version ^(project needs 3.10+^).
    echo         Download: https://www.python.org/downloads/
    echo         After installing, run: py -0p   to list available versions.
    echo.
    pause
    exit /b 1
)

for /f "delims=" %%V in ('%PY% -c "import sys; print(sys.version.split()[0])"') do set "PYVER=%%V"
echo [0/2] Python !PYVER!  ^(!PY!^)
echo.

rem ---------- 2. Install dependencies ----------
echo [1/2] Installing dependencies ...
%PY% -m pip install -r requirements.txt --quiet --no-input
if errorlevel 1 (
    echo [WARN] Default index failed, retrying with the Tsinghua mirror ...
    %PY% -m pip install -r requirements.txt --quiet --no-input -i https://pypi.tuna.tsinghua.edu.cn/simple
)
%PY% -c "import curl_cffi, cryptography" >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Dependency installation failed. Check the network and retry:
    echo         %PY% -m pip install -r requirements.txt
    echo.
    pause
    exit /b 1
)
echo [1/2] Dependencies ready.
echo.

rem ---------- 3. Run ----------
echo [2/2] Running sign-in ...
%PY% main.py
set "EXIT_CODE=%errorlevel%"

echo.
if "%EXIT_CODE%"=="0" (
    echo [DONE] Sign-in completed successfully.
) else (
    echo [WARN] Sign-in did not finish successfully. Exit code %EXIT_CODE%, see log above.
    echo        If the log says HTTP 403 / blocked from overseas, your network egress is
    echo        outside mainland China. Options:
    echo          - python netcheck.py      ^(show egress IP and whether login is blocked^)
    echo          - set runtime.proxy in config\config.json ^(e.g. socks5h://127.0.0.1:1080^)
    echo          - or run this program on a mainland China server
)
echo.
pause
endlocal & exit /b %EXIT_CODE%
