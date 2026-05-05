#!/bin/bash
# Dependancies installation scripts for CryptTraject.
# Tested on Debian 12 / Python 3.11 and Kali / Python 3.12.

set -e

echo "=== CryptTraject — Dependancies installation ==="
echo ""


# 1. Check for Python 3
if ! command -v python3 &>/dev/null; then
    echo "[ERREUR] Python 3 isnt installed."
    echo "         Install it with : sudo apt-get install -y python3"
    exit 1
fi
PYTHON_VERSION=$(python3 -c 'import sys; print(sys.version_info.minor)')
if [ "$PYTHON_VERSION" -lt 10 ]; then
    echo "[ERREUR] Python 3.10 minimum required (found : $(python3 --version))."
    exit 1
fi
echo "[OK] $(python3 --version)"


# 2. Install pip if absent
if ! python3 -m pip --version &>/dev/null; then
    echo "[INFO] pip absent — installation via get-pip.py..."
    python3 -c "import urllib.request; urllib.request.urlretrieve('https://bootstrap.pypa.io/get-pip.py', '/tmp/get-pip.py')"
    python3 /tmp/get-pip.py --user --break-system-packages
    export PATH="$HOME/.local/bin:$PATH"
fi
echo "[OK] $(python3 -m pip --version)"


# 3. Install compilation tools necessary for Pyfhel compilation
echo ""
echo "[INFO] Verification for compilation tools (g++, python3-dev)..."
MISSING_PKGS=""
dpkg -s g++ &>/dev/null       || MISSING_PKGS="$MISSING_PKGS g++"
dpkg -s python3-dev &>/dev/null || MISSING_PKGS="$MISSING_PKGS python3-dev"

if [ -n "$MISSING_PKGS" ]; then
    echo "[INFO] Missing paquets :$MISSING_PKGS"
    echo "[INFO] Installation with sudo (password required)..."
    sudo apt-get install -y $MISSING_PKGS
else
    echo "[OK] g++ et python3-dev already installed."
fi

# 4. Install Python dependancies
echo ""
echo "[INFO] Installation for Python dependancies..."
python3 -m pip install --user --break-system-packages \
    numpy \
    pygeohash \
    datasketch \
    pyfhel \
    flask \
    scikit-learn



echo ""
echo "=== Installation ended successfully ==="
echo ""
echo "To start the pipeline manually :"
echo "  python3 src/encrypt.py --limit 50"
echo "  python3 src/cluster.py"
echo ""
echo "To start the web app :"
echo "  python3 src/app.py"
echo "  Then open http://localhost:5000"
