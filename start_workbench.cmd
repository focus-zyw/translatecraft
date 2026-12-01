@echo off
cd /d "%~dp0"
if exist "C:\Users\focus\AppData\Local\Programs\Python\Python313\python.exe" (
    "C:\Users\focus\AppData\Local\Programs\Python\Python313\python.exe" -m translatecraft --web
) else (
    python -m translatecraft --web
)
