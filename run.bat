@echo off
REM ============================================================================
REM  JournalBrief launcher (Windows)
REM
REM    run.bat                 one run
REM    run.bat --check         validate setup
REM    run.bat --schedule      run daily at [schedule].time
REM    run.bat --stats         show run history
REM ============================================================================
setlocal
cd /d "%~dp0"

set "PYEXE=%~dp0.venv\Scripts\python.exe"
if not exist "%PYEXE%" set "PYEXE=python"

"%PYEXE%" journalbrief.py %*
set "RC=%ERRORLEVEL%"

REM Keep the window open on a double-click (no arguments) or on errors.
if "%~1"=="" pause
if not "%RC%"=="0" if not "%~1"=="" pause

exit /b %RC%
