@echo off
title MediaVideo
cd /d "%~dp0"
set "PY="
where py >nul 2>nul && py -3 -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=py -3"
if not defined PY python -c "import sys;sys.exit(sys.version_info<(3,9))" >nul 2>nul && set "PY=python"
if not defined PY (
  echo Python is not installed yet. Installing it now, please wait...
  winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
  if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
)
if not defined PY (
  echo.
  echo Python could not be installed by itself.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH". Then open this file again.
  pause
  exit /b 1
)
%PY% run.py %*
if errorlevel 1 pause
