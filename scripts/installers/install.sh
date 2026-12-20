#!/usr/bin/env bash
set -euo pipefail

RELEASE_TAG="${BIONEMO_RELEASE_TAG:-v2.3.0}"
ZIP_URL="https://github.com/Jorwalzzz/jorwal-labs/archive/refs/tags/${RELEASE_TAG}.zip"
SHA_URL="https://github.com/Jorwalzzz/jorwal-labs/releases/download/${RELEASE_TAG}/SHA256SUMS.txt"
HOST_ADDR="127.0.0.1"
PORT="${PORT:-8000}"

echo "== JORWAL NIM - BioNeMo Agentic Scientist - Local Offline Setup =="

echo "[1/5] Checking Python 3.12+ / uv..."
UV_BIN=$(command -v uv || true)
PY=$(command -v python3 || command -v python || true)
if [ -z "$UV_BIN" ] && [ -z "$PY" ]; then
    echo "[ERROR] Python 3.12+ (or uv) not found. Install Python 3.12+ and re-run." >&2
    exit 1
fi
if [ -n "$PY" ]; then
    if ! "$PY" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)" 2>/dev/null; then
        if [ -z "$UV_BIN" ]; then
            echo "[ERROR] Python 3.12+ is required." >&2
            exit 1
        fi
    fi
fi

verify_sha256() {
    local file_path="$1"
    local expected="${BIONEMO_ARCHIVE_SHA256:-}"
    local actual=""
    if command -v sha256sum >/dev/null 2>&1; then
        actual=$(sha256sum "$file_path" | awk '{print $1}')
    elif command -v shasum >/dev/null 2>&1; then
        actual=$(shasum -a 256 "$file_path" | awk '{print $1}')
    else
        echo "[ERROR] sha256sum or shasum is required to verify release archive integrity." >&2
        return 1
    fi

    if [ -z "$expected" ]; then
        local ver="${RELEASE_TAG#v}"
        local sums
        sums=$(curl -fsSL "$SHA_URL") || {
            echo "[ERROR] Failed to download SHA256SUMS.txt from $SHA_URL." >&2
            return 1
        }
        expected=$(printf '%s\n' "$sums" | awk -v tag="$RELEASE_TAG" -v ver="$ver" '
            $2 ~ ("^\\*?((jorwal-labs-)?" tag "\\.zip|jorwal-labs-" ver "\\.zip|bionemo\\.zip)$") { print $1; exit }
        ')
    fi

    if [ -z "$expected" ]; then
        echo "[ERROR] Missing SHA-256 digest in SHA256SUMS.txt; set BIONEMO_ARCHIVE_SHA256 to verify." >&2
        return 1
    fi

    if [ "${actual,,}" != "${expected,,}" ]; then
        echo "[ERROR] SHA-256 verification failed: expected $expected, got $actual" >&2
        return 1
    fi
}

echo "[2/5] Getting project files..."
if [ ! -f "serve_cockpit.py" ]; then
    if [ -f "../../serve_cockpit.py" ]; then
        cd ../..
    elif [ -f "bionemo-local/serve_cockpit.py" ]; then
        cd bionemo-local
    else
        command -v curl >/dev/null 2>&1 || { echo "[ERROR] curl is required to download release archive." >&2; exit 1; }
        command -v unzip >/dev/null 2>&1 || { echo "[ERROR] unzip is required to extract release archive." >&2; exit 1; }

        echo "Downloading pinned release ${RELEASE_TAG} from GitHub..."
        rm -f bionemo.zip
        rm -rf bionemo-tmp
        curl -fsSL "$ZIP_URL" -o bionemo.zip
        verify_sha256 bionemo.zip || { rm -f bionemo.zip; exit 1; }
        unzip -q bionemo.zip -d bionemo-tmp
        extracted_dir=$(find bionemo-tmp -maxdepth 1 -mindepth 1 -type d -name "jorwal-labs-*" | head -n 1 || true)
        if [ -z "$extracted_dir" ] || [ ! -f "${extracted_dir}/serve_cockpit.py" ]; then
            echo "[ERROR] Expected jorwal-labs-* repository directory not found in archive." >&2
            rm -f bionemo.zip
            rm -rf bionemo-tmp
            exit 1
        fi
        mv "$extracted_dir" bionemo-local
        rm -f bionemo.zip
        rm -rf bionemo-tmp
        cd bionemo-local
    fi
fi

echo "[3/5] Creating virtual environment..."
if [ ! -f ".venv/bin/python" ]; then
    if [ -n "$UV_BIN" ]; then
        "$UV_BIN" venv --python ">=3.12" .venv
    else
        "$PY" -m venv .venv
    fi
fi

if ! .venv/bin/python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)"; then
    echo "[ERROR] Virtual environment Python must be >= 3.12." >&2
    exit 1
fi

echo "[4/5] Installing packages..."
if [ -n "$UV_BIN" ]; then
    "$UV_BIN" pip install --python .venv/bin/python -q -e .
else
    .venv/bin/python -m pip install --disable-pip-version-check -e .
fi

if [ ! -f ".env" ]; then
    cat <<EOF > .env
HOST=${HOST_ADDR}
PORT=${PORT}
DISABLE_TRIAL_LIMIT=true
USE_MOCK=true
NVIDIA_API_KEY=
EOF
fi

echo "[5/5] Starting cockpit at http://${HOST_ADDR}:${PORT}/cockpit.html"
echo "Keep this window open. Press Ctrl+C to stop."
(
    for _ in $(seq 1 30); do
        if command -v curl >/dev/null 2>&1 && curl -fsS "http://${HOST_ADDR}:${PORT}/api/health" >/dev/null 2>&1; then
            if command -v xdg-open >/dev/null 2>&1; then
                xdg-open "http://${HOST_ADDR}:${PORT}/cockpit.html" >/dev/null 2>&1 || true
            elif command -v open >/dev/null 2>&1; then
                open "http://${HOST_ADDR}:${PORT}/cockpit.html" >/dev/null 2>&1 || true
            fi
            break
        fi
        sleep 0.5
    done
) &
exec .venv/bin/python serve_cockpit.py --host "$HOST_ADDR" --port "$PORT" --local
