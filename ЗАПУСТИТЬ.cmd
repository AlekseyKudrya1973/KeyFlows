@echo off
rem KeyFlows - launch the program
cd /d "%~dp0"
if exist "%~dp0KeyFlows.exe" (
  start "" "%~dp0KeyFlows.exe"
  exit /b 0
)
where pythonw >nul 2>nul
if errorlevel 1 (
  echo pythonw not found in PATH. Install Python 3.11+ and try again.
  pause
  exit /b 1
)
start "" pythonw "%~dp0krasivo.py" %*
