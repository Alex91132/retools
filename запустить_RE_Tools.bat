@echo off
rem RE Tools: start without the command line (Windows).
rem Finds Python 3.10 or newer, creates a private environment .venv next to this
rem file, installs the program there once and starts it in the default browser.
rem   this file            start
rem   this file --check    prepare the environment and show versions, do not start
rem RETOOLS_HEADLESS=1     start without opening the browser (on a remote server)
rem Only ASCII here: cmd.exe reads batch files in the OEM code page.
setlocal EnableExtensions
cd /d "%~dp0"

set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY goto :nopython

if not exist ".venv\Scripts\python.exe" (
    echo Creating the environment...
    %PY% -m venv .venv
    if errorlevel 1 goto :fail
)
set "VPY=.venv\Scripts\python.exe"

rem Install once; again only when pyproject.toml changes.
rem certutil prints "MD5 hash of file:", the hash, "CertUtil: ... completed" - the
rem hash is the only line of hex digits, so the locale of the other lines does not matter.
set "HASH="
for /f "delims=" %%H in ('certutil -hashfile pyproject.toml MD5 ^| findstr /r /c:"^[0-9a-fA-F][0-9a-fA-F ]*$"') do set "HASH=%%H"
set "NEED=1"
if defined HASH findstr /x /c:"%HASH%" ".venv\retools-installed.txt" >nul 2>&1 && set "NEED="
if defined NEED (
    echo Installing the program. The first time it takes a few minutes...
    "%VPY%" -m pip install --quiet --upgrade pip
    if errorlevel 1 goto :fail
    "%VPY%" -m pip install --progress-bar off -e ".[ui]"
    if errorlevel 1 goto :fail
    if defined HASH >".venv\retools-installed.txt" echo %HASH%
)

"%VPY%" -c "import retools, streamlit; print('retools', retools.__version__, '- Streamlit', streamlit.__version__)"
if errorlevel 1 goto :fail
if /i "%~1"=="--check" exit /b 0

rem By default the program is reachable only from this computer. RETOOLS_HEADLESS=1
rem is for a remote server: Streamlit defaults stay, the browser does not open.
rem showEmailPrompt false: without it Streamlit stops at its first-run question
rem "enter your email" and waits for a key, which looks like a hang.
set "EXTRA=--server.address 127.0.0.1"
if defined RETOOLS_HEADLESS set "EXTRA=--server.headless true"
echo.
echo Starting RE Tools. Keep this window open - close it to stop the program.
"%VPY%" -m streamlit run app.py --server.showEmailPrompt false --browser.gatherUsageStats false %EXTRA%
if errorlevel 1 goto :fail
exit /b 0

:nopython
echo Python 3.10 or newer is not found.
echo Install it from https://www.python.org/downloads/ - tick "Add python.exe to PATH" - and run this file again.
goto :fail

:fail
echo.
echo Stopped. Read the messages above.
pause
exit /b 1
