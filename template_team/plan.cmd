@echo off
rem plan.cmd - wrapper of plan.py for cmd and PowerShell on Windows: .context\plan.cmd COMMAND
rem Finds Python 3.8 or newer: py -3, python, python3. The Microsoft Store stub fails the version check.
setlocal
set "PLAN=%~dp0plan.py"
set "CHECK=raise SystemExit(__import__('sys').version_info < (3, 8))"

py -3 -c "%CHECK%" >nul 2>nul
if not errorlevel 1 (
    py -3 "%PLAN%" %*
    exit /b
)

python -c "%CHECK%" >nul 2>nul
if not errorlevel 1 (
    python "%PLAN%" %*
    exit /b
)

python3 -c "%CHECK%" >nul 2>nul
if not errorlevel 1 (
    python3 "%PLAN%" %*
    exit /b
)

echo ERROR: Python 3.8 or newer was not found. Install Python 3 and run the command again.
exit /b 1
