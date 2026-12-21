@echo off
cd /d "%~dp0"
venv\Scripts\python -m uvicorn server:app --host 127.0.0.1 --port 8000 > server.log 2>&1
