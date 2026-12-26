@echo off
setlocal
cd /d "%~dp0"
dotnet build desktop\TranslateCraft.csproj -c Release --nologo
if errorlevel 1 (
    echo Install the .NET 10 SDK and retry.
    pause
    exit /b 1
)
start "" "%~dp0desktop\bin\Release\net10.0-windows\TranslateCraft.exe"
