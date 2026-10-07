@echo off
rem XiXunYun auto sign-in - EVENING task (21:00) -> mark type "off work" (remark=8).
rem Registered as scheduled task "XiXunYun-Evening-2100". Log: logs\signin_evening.log
cd /d "%~dp0"
if not exist logs mkdir logs
set "XIXUNYUN_SIGN_REMARK=8"
python main.py >> "logs\signin_evening.log" 2>&1
exit /b %errorlevel%
