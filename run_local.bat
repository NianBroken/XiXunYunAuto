@echo off
rem XiXunYun auto sign-in - manual local run (uses sign settings from config.json, default "up").
rem For scheduled runs use scheduler.py instead (see README: daemon / cron / run --task).
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   XiXunYun Auto Sign-in (local run)
echo ============================================
echo.

python --version >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python was not found. Install Python 3.10+ first:
    echo         https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/2] Installing dependencies ...
python -m pip install -r requirements.txt --quiet
if errorlevel 1 (
    echo [ERROR] Failed to install dependencies. Check your network and retry.
    pause
    exit /b 1
)

echo [2/2] Running sign-in ...
python main.py
set EXIT_CODE=%errorlevel%

echo.
if "%EXIT_CODE%"=="0" (
    echo [DONE] Sign-in completed successfully.
) else (
    echo [WARN] Sign-in did not finish successfully. Exit code %EXIT_CODE%, see log above.
)
echo.
pause
exit /b %EXIT_CODE%
