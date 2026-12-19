@echo off
REM ROM DECK - standalone ROM Surface in your browser
cd /d "%~dp0"
python run-standalone.py %*
if errorlevel 1 pause
