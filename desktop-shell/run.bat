@echo off
REM Rosewood OS desktop shell (Windows).
REM Starts the Electron desktop app, which opens Rosewood OS with native roseWEB and grokCHAT windows.
REM
REM   run.bat                          start the sibling ..\rom-surface server on a free port and open it
REM   set ROSEWOOD_FULLSCREEN=1 ^&^& run.bat    start in fullscreen (F11 toggles fullscreen any time)
REM   set ROSEWOOD_URL=http://127.0.0.1:8787 ^&^& run.bat   open a Rosewood that is already running
setlocal
cd /d "%~dp0"

where node >nul 2>nul
if errorlevel 1 (
  echo Node.js and npm are required. Install them from https://nodejs.org and run this again.
  pause
  exit /b 1
)

if not exist "node_modules\.bin\electron.cmd" (
  echo Installing the desktop shell dependencies ^(first run only^)...
  call npm install --no-audit --no-fund
  if errorlevel 1 (
    pause
    exit /b 1
  )
)

call "node_modules\.bin\electron.cmd" . %*
if errorlevel 1 pause
