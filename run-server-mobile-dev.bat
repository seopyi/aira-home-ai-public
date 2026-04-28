@echo off
setlocal

if "%ARIA_SERVER_HOST%"=="" set ARIA_SERVER_HOST=0.0.0.0
if "%ARIA_SERVER_PORT%"=="" set ARIA_SERVER_PORT=8000

python -m uvicorn apps.server.main:app --host %ARIA_SERVER_HOST% --port %ARIA_SERVER_PORT% --reload
