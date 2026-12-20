@echo off
setlocal
cd /d "%~dp0"
title BioNeMo Agentic Scientist - Local Cockpit

if not exist .venv\Scripts\python.exe (
    echo ======================================================================
    echo   First-time run detected. Launching automated environment setup...
    echo ======================================================================
    if exist scripts\installers\install.bat (
        call scripts\installers\install.bat
        set "EXIT_CODE=%errorlevel%"
        if not "%EXIT_CODE%"=="0" (
            echo [ERROR] Environment setup failed with exit code %EXIT_CODE%.
            if not defined CI pause
            exit /b %EXIT_CODE%
        )
    ) else (
        echo [ERROR] Installer not found. Please install dependencies with: py -3 -m pip install -e .
        if not defined CI pause
        exit /b 1
    )
    exit /b 0
)

echo ======================================================================
echo   NVIDIA BioNeMo ^& NIM Inference Benchmark - Local Workstation
echo   Mode: Unlimited Discovery Active (Explicit Local Opt-In)
echo   Bind: http://127.0.0.1:8000/cockpit.html
echo ======================================================================
.venv\Scripts\python.exe serve_cockpit.py --host 127.0.0.1 --port 8000 --open --local
set "EXIT_CODE=%errorlevel%"
if not "%EXIT_CODE%"=="0" (
    echo [ERROR] Cockpit server exited with code %EXIT_CODE%.
    if not defined CI pause
    exit /b %EXIT_CODE%
)
if not defined CI pause
exit /b 0
