@echo off
cd /d "%~dp0"
venv\Scripts\python -m uvicorn gateway:app --host 127.0.0.1 --port 8001 > gateway.log 2>&1
