@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    call install.bat
    if errorlevel 1 (pause & exit /b 1)
)
".venv\Scripts\python.exe" monitor.py
if errorlevel 1 (
    echo.
    echo Hermes Monitor startup failed. Copy the error above.
    pause
    exit /b 1
)
