@echo off
setlocal
cd /d "%~dp0"
if "%HOST%"=="" set "HOST=127.0.0.1"
if "%PORT%"=="" set "PORT=18092"
python -u server.py --host %HOST% --port %PORT% %*
