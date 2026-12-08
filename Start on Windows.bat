@echo off
setlocal
where py >nul 2>nul
if errorlevel 1 (
    where python >nul 2>nul
    if errorlevel 1 (
        echo Install Python 3.10 or newer from https://www.python.org/downloads/
        pause
        exit /b 1
    )
    python "%~dp0Start.py"
) else (
    py -3 "%~dp0Start.py"
)
if errorlevel 1 pause
