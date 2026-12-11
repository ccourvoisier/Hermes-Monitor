@echo off
setlocal
cd /d "%~dp0"
where git >nul 2>&1 || (echo Git est requis. & exit /b 1)
if not exist ".git" (echo Cloner le depot avec git clone avant installation. & exit /b 1)
if not exist ".venv\Scripts\python.exe" (
    where py >nul 2>&1
    if errorlevel 1 (
        python -m venv .venv
    ) else (
        py -3 -m venv .venv
    )
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
echo Installation terminee. Lancer launch.bat ou configure-collector.bat.
exit /b 0
