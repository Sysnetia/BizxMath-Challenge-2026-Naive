@echo off
powershell -NoProfile -ExecutionPolicy RemoteSigned -File "%~dp0scripts\platform.ps1" start %*
set "bizmath_exit=%errorlevel%"
if not "%bizmath_exit%"=="0" if "%~1"=="" pause
exit /b %bizmath_exit%
