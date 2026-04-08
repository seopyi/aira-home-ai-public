@echo off
setlocal
python -m uvicorn apps.server.main:app --reload
