@echo off
rem Threadline in its own window. Usage: Threadline.cmd [case folder]  (default: the case opened last, else ugy.threadline)
cd /d "%~dp0"
if "%~1"=="" (
  start "" ".venv\Scripts\pythonw.exe" -m threadline.app --window
) else (
  start "" ".venv\Scripts\pythonw.exe" -m threadline.app "%~1" --window
)
