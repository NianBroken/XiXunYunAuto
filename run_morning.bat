@echo off
rem XiXunYun auto sign-in - MORNING task (07:00) -> mark type "up" for work (remark=0).
rem Registered as scheduled task "XiXunYun-Morning-0700". Log: logs\signin_morning.log
cd /d "%~dp0"
if not exist logs mkdir logs
set "XIXUNYUN_SIGN_REMARK=0"
python main.py >> "logs\signin_morning.log" 2>&1
exit /b %errorlevel%
