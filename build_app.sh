#!/usr/bin/env bash
# Build X-Plane 12 AIRAC Manager on macOS (.app) or Linux (one-file binary).
# Usage: ./build_app.sh
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="XP12-AIRAC-Manager"
SOURCE="$APP_NAME.py"
PY="${PYTHON:-python3}"

echo "=================================================="
echo " X-Plane 12 AIRAC Manager - build for $(uname -s)"
echo "=================================================="

if ! command -v "$PY" >/dev/null 2>&1; then
    echo "ERROR: $PY was not found. Install Python 3.10 or newer." >&2
    exit 1
fi

if ! "$PY" -c "import tkinter" >/dev/null 2>&1; then
    echo "ERROR: this Python has no tkinter module." >&2
    if [ "$(uname -s)" = "Linux" ]; then
        echo "On Debian/Ubuntu: sudo apt install python3-tk" >&2
    fi
    exit 1
fi

echo "[1/4] Checking PyInstaller..."
if ! "$PY" -c "import PyInstaller" >/dev/null 2>&1; then
    echo "      not found, installing..."
    "$PY" -m pip install --upgrade pip
    "$PY" -m pip install --upgrade pyinstaller \
        || "$PY" -m pip install --user --upgrade pyinstaller
fi
if ! "$PY" -c "import PyInstaller" >/dev/null 2>&1; then
    echo "ERROR: PyInstaller is still missing." >&2
    exit 1
fi

echo "[2/4] Checking drag-and-drop support..."
if ! "$PY" -c "import tkinterdnd2" >/dev/null 2>&1; then
    "$PY" -m pip install --quiet tkinterdnd2 || true
fi
EXTRA=()
if "$PY" -c "import tkinterdnd2" >/dev/null 2>&1; then
    EXTRA+=(--collect-all tkinterdnd2)
else
    echo "      tkinterdnd2 unavailable - drag and drop is off, browsing still works."
fi

echo "[3/4] Preparing icon..."
# Windows needs app_icon.ico (make_icon.py). macOS needs app_icon.icns.
ICON=()
if [ "$(uname -s)" = "Darwin" ] && [ -f "app_icon.icns" ]; then
    ICON+=(--icon="app_icon.icns")
fi

echo "[4/4] Running PyInstaller..."
if [ "$(uname -s)" = "Darwin" ]; then
    "$PY" -m PyInstaller --noconfirm --windowed --clean \
        --name "$APP_NAME" "${EXTRA[@]}" "${ICON[@]}" "$SOURCE"
    rm -rf build
    rm -f ./*.spec
    if [ ! -d "dist/$APP_NAME.app" ]; then
        echo "ERROR: dist/$APP_NAME.app was not created." >&2
        exit 1
    fi
    echo
    echo "Build OK: dist/$APP_NAME.app"
    echo "Move it to Applications. First start: right-click > Open."
else
    "$PY" -m PyInstaller --noconfirm --onefile --windowed --clean \
        --name "$APP_NAME" "${EXTRA[@]}" "$SOURCE"
    rm -rf build
    rm -f ./*.spec
    if [ ! -f "dist/$APP_NAME" ]; then
        echo "ERROR: dist/$APP_NAME was not created." >&2
        exit 1
    fi
    chmod +x "dist/$APP_NAME"
    echo
    echo "Build OK: dist/$APP_NAME"
fi

echo "Each user selects their own X-Plane 12 folder."
echo "Optional: put a targets.json next to the app to add aircraft rules."
