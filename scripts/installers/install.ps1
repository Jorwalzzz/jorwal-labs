<#
.SYNOPSIS
    JORWAL NIM - Universal PowerShell 1-Click Installer & Launcher
    Compatible with Windows PowerShell 5.1 and PowerShell 7+
#>

[CmdletBinding()]
param(
    [string]$InstallDir = "$env:USERPROFILE\jorwal-nim",
    [int]$Port = 8000,
    [string]$HostAddress = "127.0.0.1",
    [string]$PythonVersion = ">=3.12",
    [string]$ReleaseTag = "v2.3.0",
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
if ($PSVersionTable.PSVersion.Major -lt 6) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
}

function Write-Step {
    param([string]$Num, [string]$Title)
    Write-Host "`n[$Num] " -ForegroundColor Cyan -NoNewline
    Write-Host $Title -ForegroundColor White
}

function Write-Success {
    param([string]$Msg)
    Write-Host "      [OK] $Msg" -ForegroundColor Green
}

function Write-Info {
    param([string]$Msg)
    Write-Host "      [INFO] $Msg" -ForegroundColor DarkGray
}

function Test-ArchiveSha256 {
    param(
        [Parameter(Mandatory = $true)][string]$ArchivePath,
        [Parameter(Mandatory = $true)][string]$Tag
    )
    $Actual = (Get-FileHash -Path $ArchivePath -Algorithm SHA256).Hash.ToLowerInvariant()
    $Expected = $env:BIONEMO_ARCHIVE_SHA256
    if ([string]::IsNullOrWhiteSpace($Expected)) {
        $ShaUrl = "https://github.com/Jorwalzzz/jorwal-labs/releases/download/$Tag/SHA256SUMS.txt"
        $IwrParams = @{ Uri = $ShaUrl }
        if ($PSVersionTable.PSVersion.Major -lt 6) {
            $IwrParams["UseBasicParsing"] = $true
        }
        $Resp = Invoke-WebRequest @IwrParams
        $Ver = $Tag.TrimStart('v')
        foreach ($Line in ($Resp.Content -split "`n")) {
            if ($Line -match '^\s*([0-9a-fA-F]{64})\s+\*?(\S+)\s*$') {
                $Digest = $Matches[1].ToLowerInvariant()
                $FileName = $Matches[2]
                if ($FileName -in @("jorwal-labs-$Tag.zip", "jorwal-labs-$Ver.zip", "$Tag.zip", "bionemo.zip")) {
                    $Expected = $Digest
                    break
                }
            }
        }
    }
    if ([string]::IsNullOrWhiteSpace($Expected)) {
        throw "Missing SHA-256 reference in release SHA256SUMS.txt. Set BIONEMO_ARCHIVE_SHA256 or verify release assets."
    }
    if ($Actual -ne $Expected.Trim().ToLowerInvariant()) {
        throw "SHA-256 verification failed for $ArchivePath (expected $Expected, got $Actual)."
    }
}

Write-Host "==============================================================================" -ForegroundColor Green
Write-Host "  JORWAL NIM - Autonomous AI Drug Discovery Platform" -ForegroundColor Cyan
Write-Host "  Universal PowerShell Installer & Local Launcher" -ForegroundColor White
Write-Host "==============================================================================" -ForegroundColor Green

# 1. Determine Workspace Directory
Write-Step "1/5" "Determining installation directory..."

$CurrentDir = $PSScriptRoot
if (-not $CurrentDir -and (Test-Path "serve_cockpit.py")) {
    $CurrentDir = (Get-Location).Path
}

$RepoParent = if ($CurrentDir) { Join-Path $CurrentDir "..\.." } else { $null }

if ($CurrentDir -and (Test-Path (Join-Path $CurrentDir "serve_cockpit.py"))) {
    $TargetDir = (Resolve-Path $CurrentDir).Path
    Set-Location $TargetDir
    Write-Success "Running inside existing JORWAL NIM repository: $TargetDir"
} elseif ($RepoParent -and (Test-Path (Join-Path $RepoParent "serve_cockpit.py"))) {
    $TargetDir = (Resolve-Path $RepoParent).Path
    Set-Location $TargetDir
    Write-Success "Running inside existing JORWAL NIM repository: $TargetDir"
} else {
    $TargetDir = $InstallDir
    if (-not (Test-Path $TargetDir)) {
        New-Item -ItemType Directory -Path $TargetDir -Force | Out-Null
    }
    Set-Location $TargetDir
    Write-Info "Target directory: $TargetDir"

    if (-not (Test-Path (Join-Path $TargetDir "serve_cockpit.py"))) {
        Write-Info "Downloading pinned JORWAL NIM release ($ReleaseTag)..."
        $HasGit = Get-Command git -ErrorAction SilentlyContinue
        if ($HasGit) {
            Write-Info "Cloning tagged release via git..."
            & git clone --branch $ReleaseTag --depth 1 https://github.com/Jorwalzzz/jorwal-labs.git $TargetDir
            if ($LASTEXITCODE -ne 0) {
                throw "git clone failed with exit code $LASTEXITCODE."
            }
        } else {
            Write-Info "Git not detected. Downloading pinned release archive..."
            $ZipPath = Join-Path $env:TEMP "jorwal-nim-$ReleaseTag.zip"
            $ExtractPath = Join-Path $env:TEMP "jorwal-nim-extract-$ReleaseTag"
            $IwrParams = @{
                Uri = "https://github.com/Jorwalzzz/jorwal-labs/archive/refs/tags/$ReleaseTag.zip"
                OutFile = $ZipPath
            }
            if ($PSVersionTable.PSVersion.Major -lt 6) {
                $IwrParams["UseBasicParsing"] = $true
            }
            try {
                Invoke-WebRequest @IwrParams
                Test-ArchiveSha256 -ArchivePath $ZipPath -Tag $ReleaseTag
                if (Test-Path $ExtractPath) {
                    Remove-Item $ExtractPath -Recurse -Force
                }
                Expand-Archive -Path $ZipPath -DestinationPath $ExtractPath -Force
                $SubFolder = Get-ChildItem -Path $ExtractPath -Directory | Where-Object { $_.Name -like "jorwal-labs-*" } | Select-Object -First 1
                if (-not $SubFolder) {
                    throw "Expected jorwal-labs-* folder was not found inside $ZipPath."
                }
                Get-ChildItem -Path $SubFolder.FullName -Force | ForEach-Object {
                    Copy-Item -Path $_.FullName -Destination $TargetDir -Recurse -Force
                }
            } finally {
                Remove-Item $ZipPath -Force -ErrorAction SilentlyContinue
                Remove-Item $ExtractPath -Recurse -Force -ErrorAction SilentlyContinue
            }
        }
    }
    Write-Success "Repository files ready at: $TargetDir"
}

# 2. Hardware & CUDA Probe
Write-Step "2/5" "Probing hardware acceleration..."
$NvidiaSmi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
if ($NvidiaSmi) {
    try {
        $GpuOutput = @(& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null)
        if ($LASTEXITCODE -eq 0 -and $GpuOutput.Count -gt 0 -and -not [string]::IsNullOrWhiteSpace($GpuOutput[0])) {
            $GpuName = $GpuOutput[0].Trim()
            Write-Success "NVIDIA GPU Detected: $GpuName (CUDA Accelerated)"
        } else {
            Write-Info "NVIDIA driver detected; no active GPU queried."
        }
    } catch {
        Write-Info "NVIDIA driver probe skipped; continuing in CPU/Mock mode."
    }
} else {
    Write-Info "NVIDIA GPU not detected. High-efficiency CPU & Mock mode enabled (0 API cost)."
}

# 3. Python & Virtual Environment Setup
Write-Step "3/5" "Configuring isolated Python >=3.12 environment..."

$UvCmd = Get-Command uv -ErrorAction SilentlyContinue
if (-not $UvCmd -and (Test-Path "$env:USERPROFILE\.cargo\bin\uv.exe")) {
    $env:PATH = "$env:USERPROFILE\.cargo\bin;$env:PATH"
    $UvCmd = Get-Command uv -ErrorAction SilentlyContinue
}
if (-not $UvCmd -and (Test-Path "$env:LOCALAPPDATA\uv\uv.exe")) {
    $env:PATH = "$env:LOCALAPPDATA\uv;$env:PATH"
    $UvCmd = Get-Command uv -ErrorAction SilentlyContinue
}
if (-not $UvCmd -and (Test-Path "$env:USERPROFILE\.local\bin\uv.exe")) {
    $env:PATH = "$env:USERPROFILE\.local\bin;$env:PATH"
    $UvCmd = Get-Command uv -ErrorAction SilentlyContinue
}

$VenvPath = Join-Path $TargetDir ".venv"
$VenvPython = Join-Path $VenvPath "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    if ($UvCmd) {
        Write-Info "Creating virtual environment using uv (Python $PythonVersion)..."
        & uv venv --python $PythonVersion $VenvPath
        if ($LASTEXITCODE -ne 0) {
            throw "uv venv failed with exit code $LASTEXITCODE."
        }
    } else {
        $PyLauncher = Get-Command py -ErrorAction SilentlyContinue
        $PyCmd = Get-Command python -ErrorAction SilentlyContinue
        $Created = $false

        if ($PyLauncher) {
            Write-Info "Trying Python launcher (py -3)..."
            & py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
            if ($LASTEXITCODE -eq 0) {
                & py -3 -m venv $VenvPath
                if ($LASTEXITCODE -eq 0 -and (Test-Path $VenvPython)) { $Created = $true }
            }
        }

        if (-not $Created -and $PyCmd) {
            Write-Info "Trying system python -m venv..."
            & python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" 2>$null
            if ($LASTEXITCODE -eq 0) {
                & python -m venv $VenvPath
                if ($LASTEXITCODE -eq 0 -and (Test-Path $VenvPython)) { $Created = $true }
            }
        }
    }
}

if (-not (Test-Path $VenvPython)) {
    Write-Host "`n[ERROR] Could not initialize a Python 3.12+ virtual environment." -ForegroundColor Red
    Write-Host "Please install Python 3.12+ from https://www.python.org/downloads/ or install Astral uv from a verified release." -ForegroundColor Yellow
    exit 1
}

& $VenvPython -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "`n[ERROR] Active virtual environment Python is older than 3.12." -ForegroundColor Red
    exit 1
}

$PyVer = & $VenvPython -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')"
Write-Success "Active Python environment: Python $PyVer"

# 4. Dependency Installation
Write-Step "4/5" "Verifying biocompute dependencies..."
$PyProject = Join-Path $TargetDir "pyproject.toml"
$DoneFile = Join-Path $VenvPath "install.done"

$NeedsInstall = $true
if ((Test-Path $DoneFile) -and (Test-Path $PyProject)) {
    $Hash1 = (Get-FileHash $PyProject -Algorithm SHA256).Hash
    $Hash2 = (Get-FileHash $DoneFile -Algorithm SHA256).Hash
    if ($Hash1 -eq $Hash2) {
        $NeedsInstall = $false
    }
}

if ($NeedsInstall) {
    Write-Info "Installing package & dependencies via pip install -e . (RDKit, FastAPI, BioNeMo)..."
    if ($UvCmd) {
        & uv pip install --python $VenvPython -q -e .
        if ($LASTEXITCODE -ne 0) {
            throw "uv pip install failed with exit code $LASTEXITCODE."
        }
    } else {
        & $VenvPython -m pip install -q -e .
        if ($LASTEXITCODE -ne 0) {
            throw "pip install failed with exit code $LASTEXITCODE."
        }
    }
    Copy-Item -Path $PyProject -Destination $DoneFile -Force
    Write-Success "Dependencies installed and cached."
} else {
    Write-Success "Dependencies verified (cached)."
}

# 5. Local Configuration & Shortcuts
Write-Step "5/5" "Configuring local environment & desktop shortcuts..."
$EnvFile = Join-Path $TargetDir ".env"
if (-not (Test-Path $EnvFile)) {
    @"
# JORWAL NIM - Local Configuration
HOST=$HostAddress
PORT=$Port
USE_MOCK=true
DISABLE_TRIAL_LIMIT=true
NVIDIA_API_KEY=
"@ | Out-File -FilePath $EnvFile -Encoding utf8
    Write-Success "Created default .env (Mock Mode enabled, zero-credit required)"
}

$RunBat = Join-Path $TargetDir "run.bat"
@"
@echo off
cd /d "%~dp0"
title JORWAL NIM Cockpit
echo Starting JORWAL NIM Cockpit...
.venv\Scripts\python.exe serve_cockpit.py --host $HostAddress --port $Port --open --local
pause
"@ | Out-File -FilePath $RunBat -Encoding ascii

try {
    $WshShell = New-Object -ComObject WScript.Shell
    $DesktopPath = [Environment]::GetFolderPath('Desktop')
    $Shortcut = $WshShell.CreateShortcut((Join-Path $DesktopPath "JORWAL NIM Cockpit.lnk"))
    $Shortcut.TargetPath = $RunBat
    $Shortcut.WorkingDirectory = $TargetDir
    $Shortcut.Description = "Launch JORWAL NIM AI Drug Discovery Cockpit"
    $Shortcut.Save()
    Write-Success "Created Desktop shortcut: 'JORWAL NIM Cockpit'"
} catch {
    Write-Info "Desktop shortcut skipped."
}

# Launch Cockpit & Probe Active Port
Write-Host "`n==============================================================================" -ForegroundColor Green
Write-Host "  Setup Complete! Launching JORWAL NIM Cockpit..." -ForegroundColor Cyan
Write-Host "  URL: http://${HostAddress}:${Port}/cockpit.html" -ForegroundColor White
Write-Host "==============================================================================" -ForegroundColor Green

if (-not $NoBrowser) {
    $ProbeJob = Start-Job -ScriptBlock {
        param($ProbeUrl, $OpenUrl)
        for ($i = 0; $i -lt 30; $i++) {
            try {
                $r = Invoke-WebRequest -Uri $ProbeUrl -UseBasicParsing -TimeoutSec 1
                if ($r.StatusCode -eq 200) {
                    Start-Process $OpenUrl
                    break
                }
            } catch {
            }
            Start-Sleep -Milliseconds 500
        }
    } -ArgumentList "http://${HostAddress}:${Port}/api/health", "http://${HostAddress}:${Port}/cockpit.html"
}

& $VenvPython (Join-Path $TargetDir "serve_cockpit.py") --host $HostAddress --port $Port --local
$ServerExit = $LASTEXITCODE
if ($ProbeJob) {
    Remove-Job -Job $ProbeJob -Force -ErrorAction SilentlyContinue
}
if ($ServerExit -ne 0) {
    throw "serve_cockpit.py exited with code $ServerExit."
}
