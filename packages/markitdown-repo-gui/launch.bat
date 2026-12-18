@echo off
rem Double-click to start MarkItDown Repo (no console window).
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Not installed yet. Run in this folder:
  echo   uv venv .venv --python 3.12
  echo   uv pip install --python .venv\Scripts\python.exe -r requirements.txt
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" app.py
