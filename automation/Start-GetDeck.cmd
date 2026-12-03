@echo off
set "GETDECK_PROJECT=%~dp0.."
if not exist "%GETDECK_PROJECT%\.venv-automation\Scripts\pythonw.exe" (
  echo Install automation/requirements.txt in .venv-automation first.
  pause
  exit /b 1
)
start "" /D "%GETDECK_PROJECT%" "%GETDECK_PROJECT%\.venv-automation\Scripts\pythonw.exe" -m automation gui
