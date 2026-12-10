@echo off
REM ============================================================================
REM  JournalBrief setup (Windows)
REM  Creates .venv, installs dependencies, bootstraps config.toml and .env.
REM  Double-click this file once after installing Python.
REM ============================================================================
setlocal
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo.
    echo Python 3.9 or newer was not found.
    echo Install it from https://www.python.org/downloads/ and tick
    echo "Add python.exe to PATH" during installation, then run setup.bat again.
    echo.
    pause
    exit /b 1
)

echo Using Python:
%PY% --version

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in .venv ...
    %PY% -m venv .venv
    if errorlevel 1 (
        echo Failed to create the virtual environment.
        pause
        exit /b 1
    )
)

echo Installing dependencies ...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo.
    echo Dependency installation failed. Check your internet connection and retry.
    pause
    exit /b 1
)

if not exist "config.toml" (
    copy "config.example.toml" "config.toml" >nul
    echo Created config.toml from the template.
)
if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Created .env - add your API key to it.
)

echo.
echo Running self-check ...
".venv\Scripts\python.exe" journalbrief.py --check --no-analysis
set "RC=%ERRORLEVEL%"

echo.
echo Setup finished.
echo   1. Edit config.toml (keywords, feeds, schedule, proxy).
echo   2. Put your API key in .env.
echo   3. Start a run by double-clicking run.bat.
echo.
pause
exit /b %RC%
