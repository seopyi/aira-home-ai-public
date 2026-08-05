@echo off
setlocal
powershell -ExecutionPolicy Bypass -File "%~dp0tools\build_pc_assistant_exe.ps1" %*
