"""
Unit and Integration Tests for JORWAL NIM Redesigned Universal Installers.
Validates install.bat, install.ps1, install.sh, InstallerWizard.cs, download endpoints, and checksum integrity.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from serve_cockpit import app

client = TestClient(app)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_install_bat_content_and_invariants():
    bat_path = os.path.join(BASE_DIR, "scripts", "installers", "install.bat")
    assert os.path.exists(bat_path), "install.bat must exist"
    with open(bat_path, encoding="utf-8", errors="ignore") as f:
        content = f.read()

    assert "BioNeMo Agentic Scientist" in content
    assert "serve_cockpit.py" in content
    assert "venv" in content
    assert "Jorwalzzz/jorwal-labs" in content
    assert "jorwal-labs-*" in content
    assert "SHA256" in content
    assert "http://127.0.0.1:8000" in content
    assert "--host 127.0.0.1 --port 8000" in content
    assert "(3, 12)" in content
    assert "bionemo-nim-benchmark-main" not in content
    assert "refs/heads/main.zip" not in content

    # --setup-wizard mode must be detected before steps 1-4 and gate pause in :fail
    wizard_idx = content.index("--setup-wizard")
    step1_idx = content.index("[1/5]")
    assert wizard_idx < step1_idx
    fail_section = content.split(":fail", 1)[1]
    assert 'if "%WIZARD_MODE%"=="0"' in fail_section


def test_install_ps1_content_and_syntax():
    ps1_path = os.path.join(BASE_DIR, "scripts", "installers", "install.ps1")
    assert os.path.exists(ps1_path), "install.ps1 must exist"
    with open(ps1_path, encoding="utf-8", errors="ignore") as f:
        content = f.read()

    assert "JORWAL NIM" in content
    assert "serve_cockpit.py" in content
    assert "nvidia-smi" in content
    assert "uv venv --python" in content
    assert ">=3.12" in content
    assert "pip install" in content
    assert "pyproject.toml" in content
    assert "JORWAL NIM Cockpit.lnk" in content
    assert "$LASTEXITCODE" in content
    assert "SHA256" in content
    assert "127.0.0.1" in content
    assert "8000" in content
    assert "bionemo-agentic-scientist" not in content
    assert "refs/heads/main.zip" not in content
    assert "Invoke-Expression" not in content
    assert "| iex" not in content

    pwsh = shutil.which("powershell") or shutil.which("pwsh")
    if pwsh is not None:
        parse_cmd = (
            "$errs = $null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1_path}', [ref]$null, [ref]$errs); "
            "if ($errs -and $errs.Count -gt 0) { $errs | ForEach-Object { Write-Error $_.Message }; exit 1 }"
        )
        proc = subprocess.run([pwsh, "-NoProfile", "-Command", parse_cmd], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"PowerShell syntax check failed: {proc.stderr}"


def test_install_sh_content_and_syntax():
    sh_path = os.path.join(BASE_DIR, "scripts", "installers", "install.sh")
    assert os.path.exists(sh_path), "install.sh must exist"
    with open(sh_path, encoding="utf-8", errors="ignore") as f:
        content = f.read()

    assert "BioNeMo Agentic Scientist" in content
    assert "serve_cockpit.py" in content
    assert "venv" in content
    assert "Jorwalzzz/jorwal-labs" in content
    assert "jorwal-labs-*" in content
    assert "sha256sum" in content
    assert "command -v curl" in content
    assert "command -v unzip" in content
    assert "127.0.0.1" in content
    assert "8000" in content
    assert "(3, 12)" in content
    assert "bionemo-nim-benchmark-main" not in content
    assert "refs/heads/main.zip" not in content

    bash_bin = shutil.which("bash")
    if bash_bin is not None and sys.platform != "win32":
        proc = subprocess.run([bash_bin, "-n", sh_path], capture_output=True, text=True, check=False)
        assert proc.returncode == 0, f"bash -n failed: {proc.stderr}"


def test_installer_wizard_cs_invariants():
    cs_path = os.path.join(BASE_DIR, "scripts", "installers", "InstallerWizard.cs")
    assert os.path.exists(cs_path), "InstallerWizard.cs must exist"
    with open(cs_path, encoding="utf-8", errors="ignore") as f:
        content = f.read()

    assert "Jorwalzzz/jorwal-labs" in content
    assert "File.Exists(installBat)" in content
    assert "File.Exists(runBat)" in content
    assert "SHA256" in content
    assert "DefaultPort = 8000" in content
    assert "bionemo-agentic-scientist" not in content
    assert "refs/heads/main.zip" not in content


@pytest.mark.parametrize(
    ("endpoint", "expected_filename", "marker"),
    [
        ("/api/download/installer-windows", "install.bat", "BioNeMo Agentic Scientist"),
        ("/api/download/setup-exe", "install.bat", "BioNeMo Agentic Scientist"),
        ("/api/download/installer-unix", "install.sh", "BioNeMo Agentic Scientist"),
        ("/api/download/installer-powershell", "install.ps1", "JORWAL NIM"),
    ],
)
def test_installer_api_endpoints(endpoint: str, expected_filename: str, marker: str):
    resp = client.get(endpoint)
    assert resp.status_code == 200
    assert marker in resp.text
    assert f"attachment; filename={expected_filename}" in resp.headers.get("content-disposition", "")


def test_checksums_includes_all_installers():
    resp = client.get("/api/download/checksums")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "success"
    for fname in ("install.bat", "install.sh", "install.ps1", "InstallerWizard.cs", "pyproject.toml"):
        assert fname in data["checksums"]
        assert data["checksums"][fname] is not None


def test_setup_guide_endpoint():
    resp = client.get("/api/setup-guide")
    assert resp.status_code == 200
    data = resp.json()
    assert "install.ps1" in data["windows_powershell"]
    assert "install.sh" in data["unix_curl"]
    assert "docker" in data
    assert "| iex" not in data["windows_powershell"]
    assert "| bash" not in data["unix_curl"]
