#!/bin/bash
# Script d'installation des dépendances pour CryptTraject.
# Testé sur Debian 12 / Python 3.11.

set -e

echo "=== CryptTraject — Installation des dépendances ==="
echo ""

# 1. Vérifier Python 3
if ! command -v python3 &>/dev/null; then
    echo "[ERREUR] Python 3 n'est pas installé."
    echo "         Installez-le avec : sudo apt-get install -y python3"
    exit 1
fi
PYTHON_VERSION=$(python3 -c 'import sys; print(sys.version_info.minor)')
if [ "$PYTHON_VERSION" -lt 10 ]; then
    echo "[ERREUR] Python 3.10 minimum requis (trouvé : $(python3 --version))"
    exit 1
fi
echo "[OK] $(python3 --version)"

# 2. Installer pip si absent
if ! python3 -m pip --version &>/dev/null; then
    echo "[INFO] pip absent — installation via get-pip.py..."
    python3 -c "import urllib.request; urllib.request.urlretrieve('https://bootstrap.pypa.io/get-pip.py', '/tmp/get-pip.py')"
    python3 /tmp/get-pip.py --user --break-system-packages
    export PATH="$HOME/.local/bin:$PATH"
fi
echo "[OK] $(python3 -m pip --version)"

# 3. Installer les dépendances système nécessaires à la compilation de Pyfhel
echo ""
echo "[INFO] Vérification des outils de compilation (g++, python3-dev)..."
MISSING_PKGS=""
dpkg -s g++ &>/dev/null       || MISSING_PKGS="$MISSING_PKGS g++"
dpkg -s python3-dev &>/dev/null || MISSING_PKGS="$MISSING_PKGS python3-dev"

if [ -n "$MISSING_PKGS" ]; then
    echo "[INFO] Paquets manquants :$MISSING_PKGS"
    echo "[INFO] Installation avec sudo (mot de passe requis)..."
    sudo apt-get install -y $MISSING_PKGS
else
    echo "[OK] g++ et python3-dev déjà installés."
fi

# 4. Installer les dépendances Python
echo ""
echo "[INFO] Installation des dépendances Python..."
python3 -m pip install --user --break-system-packages \
    numpy \
    pygeohash \
    datasketch \
    pyfhel \
    flask \
    scikit-learn    

echo ""
echo "=== Installation terminée avec succès ==="
echo ""
echo "Pour lancer le pipeline :"
echo "  python3 src/encrypt.py --limit 50"
echo "  python3 src/cluster.py"
echo ""
echo "Pour lancer l'interface web :"
echo "  python3 src/app.py"
echo "  Puis ouvrir http://localhost:5000"
