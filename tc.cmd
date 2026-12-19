@echo off
setlocal
set "APP_DIR=%~dp0"
if "%PYTHONPATH%"=="" (
    set "PYTHONPATH=%APP_DIR%"
) else (
    set "PYTHONPATH=%APP_DIR%;%PYTHONPATH%"
)
if exist "%APP_DIR%.venv\Scripts\python.exe" (
    "%APP_DIR%.venv\Scripts\python.exe" -m translatecraft %*
    exit /b %ERRORLEVEL%
)
py -3 --version >nul 2>&1
if %ERRORLEVEL%==0 (
    py -3 -m translatecraft %*
    exit /b %ERRORLEVEL%
)
python -m translatecraft %*
exit /b %ERRORLEVEL%
