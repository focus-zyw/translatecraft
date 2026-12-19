@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" -m translatecraft --web
    exit /b %ERRORLEVEL%
)
py -3 --version >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 -m translatecraft --web
    exit /b %ERRORLEVEL%
)
python --version >nul 2>&1
if %ERRORLEVEL%==0 (
    python -m translatecraft --web
    exit /b %ERRORLEVEL%
)
echo [TranslateCraft] 未检测到 Python，请先安装 Python 3.10+ 并运行 setup.cmd。
pause
exit /b 1
