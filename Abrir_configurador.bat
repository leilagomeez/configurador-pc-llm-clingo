@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo No encuentro el entorno .venv. Coloca estos archivos en la carpeta del proyecto.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" app_web.py
if errorlevel 1 pause
