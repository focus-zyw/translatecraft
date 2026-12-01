@echo off
cd /d "%~dp0"
if exist "C:\Users\focus\AppData\Local\Programs\Python\Python313\pythonw.exe" (
    start "" "C:\Users\focus\AppData\Local\Programs\Python\Python313\pythonw.exe" -m translatecraft
) else (
    start "" pythonw.exe -m translatecraft
)
