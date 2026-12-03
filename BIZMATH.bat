@echo off
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\platform.ps1" start
if errorlevel 1 pause
