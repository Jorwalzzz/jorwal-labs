#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

if [ ! -x ".venv/bin/python" ]; then
    echo "======================================================================"
    echo "  First-time run detected. Launching automated environment setup..."
    echo "======================================================================"
    if [ -f "scripts/installers/install.sh" ]; then
        bash scripts/installers/install.sh || {
            status=$?
            echo "[ERROR] Environment setup failed with exit status ${status}." >&2
            exit "${status}"
        }
    else
        echo "[ERROR] Installer not found. Please install dependencies with: python3 -m pip install -e ." >&2
        exit 1
    fi
    exit 0
fi

echo "======================================================================"
echo "  NVIDIA BioNeMo & NIM Inference Benchmark - Local Workstation"
echo "  Mode: Unlimited Discovery Active (Explicit Local Opt-In)"
echo "  Bind: http://127.0.0.1:8000/cockpit.html"
echo "======================================================================"
if [ -f "serve_cockpit.py" ]; then
    .venv/bin/python serve_cockpit.py --host 127.0.0.1 --port 8000 --open --local || {
        status=$?
        echo "[ERROR] Cockpit server exited with status ${status}." >&2
        exit "${status}"
    }
else
    .venv/bin/python -m bionemo_benchmark.cli.serve --host 127.0.0.1 --port 8000 --open --local || {
        status=$?
        echo "[ERROR] Cockpit server exited with status ${status}." >&2
        exit "${status}"
    }
fi
