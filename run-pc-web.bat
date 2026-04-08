@echo off
setlocal
cd /d "%~dp0apps\pc-assistant"
python -m uvicorn web_app:app --reload
