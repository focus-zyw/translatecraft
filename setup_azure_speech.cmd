@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m translatecraft.speech_config
) else (
    py -3 -m translatecraft.speech_config
)
pause
