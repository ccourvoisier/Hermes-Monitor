@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    call install.bat
    if errorlevel 1 exit /b 1
)
".venv\Scripts\python.exe" updater.py
if errorlevel 1 (
    echo Mise a jour en echec.
    pause
    exit /b 1
)
echo Mise a jour OK. Relancer le widget ou la tache du collecteur.
