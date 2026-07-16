@echo off
REM One-click start: serves the built frontend + API at http://127.0.0.1:8000
cd /d "%~dp0backend"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
