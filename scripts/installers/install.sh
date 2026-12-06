#!/usr/bin/env bash
set -euo pipefail
ZIP_URL="https://github.com/Jorwalzzz/jorwal-labs/archive/refs/heads/main.zip"

echo "== JORWAL NIM — BioNeMo Agentic Scientist - Local Offline Setup =="

echo "[1/5] Checking Python / uv..."
UV_BIN=$(command -v uv || true)
PY=$(command -v python3 || command -v python || true)
if [ -z "$UV_BIN" ] && [ -z "$PY" ]; then
    echo "[ERROR] Python 3.12+ (or uv) not found. Install Python 3.12+ and re-run."
    exit 1
fi
if [ -n "$PY" ]; then
    if ! "$PY" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" 2>/dev/null; then
        if [ -z "$UV_BIN" ]; then
            echo "[ERROR] Python 3.12+ is required."
            exit 1
        fi
    fi
fi

echo "[2/5] Getting project files..."
if [ ! -f "serve_cockpit.py" ]; then
    if [ -f "../../serve_cockpit.py" ]; then
        cd ../..
    elif [ -f "bionemo-local/serve_cockpit.py" ]; then
        cd bionemo-local
    else
        echo "Downloading from GitHub..."
        curl -sSL "$ZIP_URL" -o bionemo.zip
        unzip -q bionemo.zip -d bionemo-tmp
        mv bionemo-tmp/bionemo-nim-benchmark-main bionemo-local
        rm -f bionemo.zip
        rm -rf bionemo-tmp
        cd bionemo-local
    fi
fi

echo "[3/5] Creating virtual environment..."
if [ ! -f ".venv/bin/python" ]; then
    if [ -n "$UV_BIN" ]; then
        "$UV_BIN" venv --python 3.14 .venv
    else
        "$PY" -m venv .venv
    fi
fi

echo "[4/5] Installing packages..."
if [ -n "$UV_BIN" ]; then
    "$UV_BIN" pip install --python .venv/bin/python -q -e .
else
    .venv/bin/python -m pip install --disable-pip-version-check -e .
fi

if [ ! -f ".env" ]; then
    cat <<EOF > .env
DISABLE_TRIAL_LIMIT=true
USE_MOCK=true
NVIDIA_API_KEY=
EOF
fi

echo "[5/5] Starting cockpit at http://localhost:8000"
echo "Keep this window open. Press Ctrl+C to stop."
(sleep 3 && { command -v xdg-open >/dev/null && xdg-open http://localhost:8000 || open http://localhost:8000 || true; }) &
.venv/bin/python serve_cockpit.py
