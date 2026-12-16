@echo off
REM ============================================================================
REM Build Claudio: stamp the version, run PyInstaller, then compile the installer.
REM
REM Run this from anywhere; it locates the repo root itself. Order matters: the
REM stamp step writes Project\_build_info.py and syncs installer.iss BEFORE
REM PyInstaller bundles the app, so the built app reports the correct build.
REM
REM Bump the semantic version in Project\version.py by hand before a release;
REM this script never changes it.
REM ============================================================================
setlocal
cd /d "%~dp0.."

echo === 1/3 Stamping build (version + git hash) ===
".venv\Scripts\python.exe" "ProjectBuilds\stamp_build.py"
if errorlevel 1 goto :error

echo.
echo === 2/3 Building app with PyInstaller ===
REM workpath/distpath keep PyInstaller's two output trees inside ProjectBuilds
REM instead of dropping build\ and dist\ at the repo root. installer.iss packages
REM ProjectBuilds\dist\Claudio, so the two must agree.
".venv\Scripts\python.exe" -m PyInstaller "ProjectBuilds\pickup.spec" --noconfirm ^
    --workpath "ProjectBuilds\build" --distpath "ProjectBuilds\dist"
if errorlevel 1 goto :error

echo.
echo === 3/3 Compiling installer with Inno Setup ===
REM Check the usual Inno Setup locations, including a per-user install under
REM LocalAppData.
set "ISCC="
for %%P in (
    "%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
    "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
    "%ProgramFiles%\Inno Setup 6\ISCC.exe"
) do if not defined ISCC if exist "%%~P" set "ISCC=%%~P"

if defined ISCC (
    "%ISCC%" "ProjectBuilds\installer.iss"
    if errorlevel 1 goto :error
) else (
    echo Inno Setup compiler not found in the usual locations.
    echo Open ProjectBuilds\installer.iss in the Inno Setup IDE and compile it manually.
    goto :error
)

echo.
echo Build complete.
goto :eof

:error
echo.
echo Build FAILED. See the output above.
exit /b 1
