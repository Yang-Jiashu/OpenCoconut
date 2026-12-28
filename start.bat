@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if errorlevel 1 (
  python -X utf8 run.py %*
) else (
  py -3 -X utf8 run.py %*
)
if errorlevel 1 (
  echo Check README.md and install Python 3.9 or newer.
  pause
  exit /b 1
)
