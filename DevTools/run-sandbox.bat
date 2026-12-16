@echo off
REM Launch a DEV window on an isolated sandbox folder, so it can run alongside
REM the installed Claudio instead of fighting it for the same-folder lock.
REM Pass a folder as the first argument to use that instead of the default.
REM
REM CLAUDE_START_DIR is SET here, never inherited. A Claude Code session started
REM by Claudio already carries the parent window's project folder in that
REM variable, so honouring an existing value would open this window on the very
REM folder the sandbox exists to avoid, and the lock would refuse it.
setlocal
cd /d "%~dp0.."
set "SANDBOX=%~1"
if not defined SANDBOX set "SANDBOX=%USERPROFILE%\ClaudeSandbox"
if not exist "%SANDBOX%" (
    echo Creating sandbox folder: %SANDBOX%
    mkdir "%SANDBOX%"
)
echo Sandbox folder: %SANDBOX%
set "CLAUDE_START_DIR=%SANDBOX%"
set "CLAUDE_TERM_LABEL=DEV"
start "" ".venv\Scripts\pythonw.exe" "Project\main.py"
