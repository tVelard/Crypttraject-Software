# CryptTrajec

Porjet inté

## Securite integree

La securite repose sur des hooks pre-commit qui s'executent localement avant chaque commit :

**Detection de secrets** : Gitleaks scanne le diff pour detecter des secrets (cles API, tokens, mots de passe) avant qu'ils n'atteignent le repository. Le `.gitignore` bloque egalement les fichiers sensibles (.env, cles privees, credentials cloud).

**Analyse statique (SAST)** : Bandit analyse le code Python pour detecter les failles de securite courantes (injections SQL, utilisation de fonctions dangereuses, etc.).

**Audit des dependances (SCA)** : pip-audit verifie les vulnerabilites connues (CVE) dans les dependances listees dans `requirements.txt`. Le hook se declenche automatiquement quand ce fichier est modifie.

## Installation

```bash
# Cloner le repository
git clone https://github.com/tVelard/CryptTraject.git
cd CryptTraject

# Creer l'environnement virtuel
python -m venv .venv
source .venv/bin/activate

# Installer les dependances
pip install -r requirements.txt
pip install -r requirements-dev.txt

# Configurer les hooks pre-commit
pre-commit install

# Copier et renseigner les variables d'environnement
cp .env.example .env
# Editer .env avec vos valeurs reelles
```

## Commandes utiles

```bash

# Lancer Bandit manuellement
bandit -r src/ -ll

# Auditer les dependances
pip-audit --requirement requirements.txt

# Build de l'image Docker
docker build -t crypt-traject .

# Lancer le conteneur
docker run -d --env-file .env -p 8000:8000 crypt-traject
```

## Deploiement Docker

Le Dockerfile utilise un build multi-stage : une etape de build installe les dependances, puis l'image finale ne contient que le code et les paquets necessaires. L'application tourne sous un utilisateur non-root pour limiter les risques en cas de compromission.

```bash
# Build
docker build -t crypt-traject .

# Run
docker run -d \
  --env-file .env \
  -p 8000:8000 \
  --name crypt-traject \
  crypt-traject

# Verifier le healthcheck
docker inspect --format='{{.State.Health.Status}}' crypt-traject
```
