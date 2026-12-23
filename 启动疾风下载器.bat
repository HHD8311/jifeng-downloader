@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

where pythonw >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到 Python，请先安装 Python 3.10 以上版本并勾选 "Add to PATH"。
    pause
    exit /b 1
)

start "" pythonw "%~dp0run.py" %*
exit /b 0
