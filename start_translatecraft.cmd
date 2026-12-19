@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist "%~dp0.venv\Scripts\translatecraft-gui.exe" (
    start "" "%~dp0.venv\Scripts\translatecraft-gui.exe"
    exit /b 0
)
if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" -m translatecraft
    exit /b 0
)
py -3 --version >nul 2>&1
if not errorlevel 1 (
    where pyw >nul 2>&1
    if not errorlevel 1 (
        start "" pyw -3 -m translatecraft
        exit /b 0
    )
)
where pythonw >nul 2>&1
if not errorlevel 1 (
    start "" pythonw -m translatecraft
    exit /b 0
)
echo [TranslateCraft] 未检测到 Python，请先安装 Python 3.10+ 并运行 setup.cmd。
pause
exit /b 1
