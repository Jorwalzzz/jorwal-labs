@echo off
setlocal EnableExtensions
title BioNeMo Agentic Scientist - Local Setup

set "WIZARD_MODE=0"
if /i "%~1"=="--setup-wizard" set "WIZARD_MODE=1"

set "RELEASE_TAG=v2.3.0"
if defined BIONEMO_RELEASE_TAG set "RELEASE_TAG=%BIONEMO_RELEASE_TAG%"
set "ZIP_URL=https://github.com/Jorwalzzz/jorwal-labs/archive/refs/tags/%RELEASE_TAG%.zip"
set "SHA_URL=https://github.com/Jorwalzzz/jorwal-labs/releases/download/%RELEASE_TAG%/SHA256SUMS.txt"

echo ======================================================================
echo   JORWAL NIM - BioNeMo Agentic Scientist - Local Offline Setup
echo ======================================================================

echo [1/5] Checking Python 3.12+...
set "PY="
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY (
    echo [ERROR] Python 3.12 or newer was not found. Install it from https://www.python.org/downloads/
    echo         and tick "Add python.exe to PATH" in the installer, then run this file again.
    goto :fail
)

echo [2/5] Getting project files...
if exist serve_cockpit.py goto :have_files
if exist ..\..\serve_cockpit.py (
    cd /d ..\..
    goto :have_files
)
if exist bionemo-local\serve_cockpit.py goto :enter_dir
echo Downloading pinned release %RELEASE_TAG% from GitHub...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference = 'Stop'; [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; " ^
  "Invoke-WebRequest -Uri '%ZIP_URL%' -OutFile 'bionemo.zip' -UseBasicParsing; " ^
  "$actual = (Get-FileHash -Path 'bionemo.zip' -Algorithm SHA256).Hash.ToLowerInvariant(); " ^
  "$expected = $env:BIONEMO_ARCHIVE_SHA256; " ^
  "if ([string]::IsNullOrWhiteSpace($expected)) { " ^
  "  $sums = (Invoke-WebRequest -Uri '%SHA_URL%' -UseBasicParsing).Content -split \"`n\"; " ^
  "  $tag = '%RELEASE_TAG%'; $ver = $tag.TrimStart('v'); " ^
  "  foreach ($line in $sums) { " ^
  "    if ($line -match '^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$') { " ^
  "      $h = $Matches[1].ToLowerInvariant(); $fn = $Matches[2]; " ^
  "      if ($fn -in @(\"jorwal-labs-$tag.zip\", \"jorwal-labs-$ver.zip\", \"$tag.zip\", 'bionemo.zip')) { $expected = $h; break } " ^
  "    } " ^
  "  } " ^
  "}; " ^
  "if ([string]::IsNullOrWhiteSpace($expected)) { throw 'Missing SHA-256 reference in SHA256SUMS.txt; set BIONEMO_ARCHIVE_SHA256 or verify release.' }; " ^
  "if ($actual -ne $expected.Trim().ToLowerInvariant()) { throw \"SHA-256 verification failed: expected $expected got $actual\" }; " ^
  "if (Test-Path 'bionemo-tmp') { Remove-Item 'bionemo-tmp' -Recurse -Force }; " ^
  "Expand-Archive -Path 'bionemo.zip' -DestinationPath 'bionemo-tmp' -Force"
if errorlevel 1 (
    if exist bionemo.zip del /f /q bionemo.zip
    if exist bionemo-tmp rmdir /s /q bionemo-tmp
    echo [ERROR] Download or SHA-256 verification failed. Check your connection and release checksums.
    goto :fail
)
set "EXTRACTED_DIR="
for /d %%D in (bionemo-tmp\jorwal-labs-*) do set "EXTRACTED_DIR=%%~fD"
if not defined EXTRACTED_DIR (
    echo [ERROR] Expected jorwal-labs-* directory was not found inside release archive.
    if exist bionemo.zip del /f /q bionemo.zip
    if exist bionemo-tmp rmdir /s /q bionemo-tmp
    goto :fail
)
move "%EXTRACTED_DIR%" bionemo-local >nul
if errorlevel 1 (
    echo [ERROR] Failed to stage bionemo-local directory.
    goto :fail
)
del /f /q bionemo.zip
rmdir /s /q bionemo-tmp
:enter_dir
cd /d bionemo-local
:have_files
if not exist serve_cockpit.py (
    echo [ERROR] serve_cockpit.py not found in target directory.
    goto :fail
)

echo [3/5] Creating virtual environment...
if not exist .venv\Scripts\python.exe %PY% -m venv .venv
if errorlevel 1 (
    echo [ERROR] Could not create the virtual environment.
    goto :fail
)

echo [4/5] Installing packages. This can take a few minutes, please wait...
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -e .
if errorlevel 1 (
    echo [ERROR] Package install failed. Scroll up to see which package failed.
    goto :fail
)

if not exist .env (
    echo HOST=127.0.0.1> .env
    echo PORT=8000>> .env
    echo DISABLE_TRIAL_LIMIT=true>> .env
    echo USE_MOCK=true>> .env
    echo NVIDIA_API_KEY=>> .env
)

if not exist run.bat (
    echo @echo off> run.bat
    echo cd /d "%%~dp0">> run.bat
    echo title BioNeMo Discovery Cockpit>> run.bat
    echo .venv\Scripts\python.exe serve_cockpit.py --host 127.0.0.1 --port 8000 --open --local>> run.bat
    echo pause>> run.bat
)

if "%WIZARD_MODE%"=="1" (
    echo Setup completed for wizard.
    exit /b 0
)

echo [5/5] Starting the cockpit at http://127.0.0.1:8000/cockpit.html
echo Keep this window open. Press Ctrl+C to stop.
start "" powershell -NoProfile -Command "for ($i=0; $i -lt 30; $i++) { try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 1; if ($r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000/cockpit.html'; break } } catch {}; Start-Sleep -Milliseconds 500 }"
.venv\Scripts\python.exe serve_cockpit.py --host 127.0.0.1 --port 8000 --local
echo.
echo The server stopped. See any error above.
goto :fail

:fail
echo.
if "%WIZARD_MODE%"=="0" (
    if not defined CI pause
)
exit /b 1
