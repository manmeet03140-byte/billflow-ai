@echo off
title BillFlow AI - Local Invoice Automation
cd /d "%~dp0"

echo Starting local AI engine (Ollama)...
start "" /min ollama serve
timeout /t 3 /nobreak >nul

echo Starting BillFlow AI Dashboard...
start "" http://127.0.0.1:8000
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
pause