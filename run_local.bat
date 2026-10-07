@echo off
rem 习讯云自动签到 —— 本地一键运行脚本（Windows）
rem 第一次运行会自动安装依赖，之后每天双击本脚本或配合任务计划程序即可自动签到。
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo   习讯云自动签到（本地运行）
echo ============================================
echo.

rem 检查 Python 是否可用
python --version >nul 2>&1
if errorlevel 1 (
    echo [错误] 未找到 Python，请先安装 Python 3.10 或更高版本：
    echo        https://www.python.org/downloads/
    pause
    exit /b 1
)

echo [1/2] 检查并安装依赖……
python -m pip install -r requirements.txt --quiet
if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
)

echo [2/2] 开始执行签到……
python main.py
set EXIT_CODE=%errorlevel%

echo.
if "%EXIT_CODE%"=="0" (
    echo [完成] 签到流程执行成功。
) else (
    echo [提示] 签到流程未成功完成，退出码 %EXIT_CODE%，请查看上方日志。
)
echo.
pause
exit /b %EXIT_CODE%
