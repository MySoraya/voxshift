@echo off
rem Lance VoxShift sous Windows (interface graphique)
cd /d "%~dp0\.."
if not exist ".venv\Scripts\voxshift.exe" (
  echo VoxShift n'est pas installe : lancez scripts\install.ps1
  pause
  exit /b 1
)
start "" ".venv\Scripts\voxshift.exe"
