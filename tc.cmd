@echo off
setlocal
set "APP_DIR=%~dp0"
pushd "%APP_DIR%"
if exist "C:\Users\focus\AppData\Local\Programs\Python\Python313\python.exe" (
    "C:\Users\focus\AppData\Local\Programs\Python\Python313\python.exe" -m translatecraft %*
) else (
    python -m translatecraft %*
)
set "EXIT_CODE=%ERRORLEVEL%"
popd
exit /b %EXIT_CODE%
