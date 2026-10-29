@echo off
rem =====================================================================
rem  XiXunYun - stop the web console and scheduler started by start_all.bat
rem  Only touches python processes running webui.py / scheduler.py.
rem =====================================================================
setlocal
chcp 65001 >nul
cd /d "%~dp0"

echo Stopping XiXunYun (web console + scheduler) ...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0win_service.ps1" -Action stop
echo.
echo Done. If a console window is still open, just close it.
echo.
pause
endlocal
