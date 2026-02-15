# My Secure App

Environnement de developpement securise avec pipeline CI/CD integree.

## Securite integree

Ce repository inclut les mecanismes de securite suivants, actifs des le premier commit :

**Analyse statique (SAST)** : Bandit analyse le code Python a chaque push et pull request. Les findings de severite HIGH bloquent le merge.

**Audit des dependances (SCA)** : pip-audit verifie les vulnerabilites connues (CVE) dans toutes les dependances. Toute vulnerabilite connue bloque le merge.

**Detection de secrets** : Gitleaks scanne l'historique Git complet pour detecter des secrets commites accidentellement. Un `.gitignore` robuste et des hooks pre-commit fournissent une protection supplementaire.

**Scan de conteneurs** : Trivy analyse les images Docker avant tout deploiement. Les vulnerabilites CRITICAL et HIGH bloquent le pipeline.

**Qualite de code** : Ruff (linting + formatting) et Mypy (typage statique) assurent la coherence et la maintenabilite.

## Prerequis

- Python 3.12+
- Docker
- Git avec 2FA active sur votre compte GitHub

## Installation

```bash
# Cloner le repository
git clone git@github.com:votre-org/my-secure-app.git
cd my-secure-app

# Creer l'environnement virtuel
python -m venv .venv
source .venv/bin/activate

# Installer les dependances (y compris dev)
pip install -r requirements.txt
pip install -e ".[dev]"

# Configurer les hooks pre-commit
pre-commit install

# Copier et renseigner les variables d'environnement
cp .env.example .env
# Editer .env avec vos valeurs reelles
```

## Commandes utiles

```bash
# Lancer les tests
pytest

# Lancer Bandit manuellement
bandit -r src/ -ll

# Auditer les dependances
pip-audit -r requirements.txt

# Verifier le formatage
ruff check src/ tests/
ruff format --check src/ tests/

# Build et scan de l'image Docker
docker build -t my-secure-app .
trivy image my-secure-app
```

## Structure du projet

```
.
├── .github/
│   ├── workflows/
│   │   └── security.yml          # Pipeline CI/CD securite
│   ├── CODEOWNERS                # Revue obligatoire
│   ├── PULL_REQUEST_TEMPLATE.md  # Checklist PR
│   └── REPOSITORY_SETTINGS.yml   # Guide de configuration
├── src/                          # Code source
├── tests/                        # Tests
├── .env.example                  # Template variables d'environnement
├── .gitignore                    # Protection anti-fuite
├── .pre-commit-config.yaml       # Hooks locaux
├── Dockerfile                    # Build multi-stage securise
├── pyproject.toml                # Configuration outils
└── README.md
```

## Configuration du repository GitHub

Apres creation du repository prive, appliquer les regles decrites dans `.github/REPOSITORY_SETTINGS.yml` :

1. Activer 2FA obligatoire (organisation) ou sur votre compte personnel
2. Configurer les branch protection rules sur `main` et `develop`
3. Renseigner les secrets dans Settings > Secrets and variables > Actions
4. Activer GitHub Advanced Security (si disponible) pour les alertes SARIF
