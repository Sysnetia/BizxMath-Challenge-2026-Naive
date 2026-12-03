@echo off
call "%~dp0BIZMATH.bat" --design --mode research %*
exit /b %errorlevel%
