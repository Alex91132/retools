@echo off
rem RE Tools: start without the command line (Windows).
rem Everything is done by launch.py next to this file: it creates the environment .venv,
rem installs the program there once and starts it in the default browser. The messages
rem are printed by launch.py in Russian; this file stays ASCII-only, because cmd.exe
rem reads batch files in the OEM code page.
rem   this file            start
rem   this file --check    prepare the environment and show versions, do not start
rem   RETOOLS_HEADLESS=1   server mode: listen on all interfaces, do not open the browser
title RE Tools
setlocal EnableExtensions
cd /d "%~dp0"
py -3 launch.py %*
if not errorlevel 9009 goto :done
python launch.py %*
:done
if errorlevel 9009 echo Python 3.10 or newer is not found. Install it from https://www.python.org/downloads/ and run this file again.
if errorlevel 1 pause
exit /b %errorlevel%
