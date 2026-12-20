@echo off
title VyaparSetu Offline Software
cd /d "%~dp0"
echo ==================================================
echo   Launching VyaparSetu (Offline Local Mode)...
echo ==================================================

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" main_desktop.py
) else if exist "%LOCALAPPDATA%\Programs\Python311\python.exe" (
    "%LOCALAPPDATA%\Programs\Python311\python.exe" main_desktop.py
) else (
    python main_desktop.py
)
pause
