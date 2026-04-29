# CryptTraject

Pipeline de chiffrement homomorphe de trajectoires GPS provennat du dataset GeoLife de Microsoft.  
Chaque trajectoire est convertie en signature MinHash puis chiffrée avec le schéma **BFV** via [Pyfhel](https://github.com/ibarrond/Pyfhel), permettant des calculs de similarité côté serveur sans jamais exposer les données brutes.

---

## Principe de fonctionnement

```
Fichiers .plt (Geolife)
        │
        ▼
  Points GPS (lat, lon)
        │
        ▼  pygeohash
  Ensemble de cellules geohash  ← précision configurable (défaut : 6 ≈ 1,2 km)
        │
        ▼  datasketch
  Signature MinHash (vecteur de 128 entiers)  ← estimation de similarité Jaccard
        │
        ▼  Pyfhel / BFV
  Chiffré homomorphe (1 ciphertext par trajectoire)
        │
        ▼
  Fichiers .pkl de sortie
```

### Pourquoi BFV ?

- **BFV** (Brakerski-Fan-Vercauteren) opère sur des **entiers exacts** dans Z_t, ce qui est naturel pour des signatures MinHash.
- Son encodage **batch (SIMD)** empaquette toute la signature (128 valeurs) dans un seul chiffré.
- Contrairement à CKKS (nombres approchés), BFV préserve l'**égalité exacte** des valeurs — indispensable pour l'estimation Jaccard côté serveur.

| Paramètre | Valeur | Explication |
|-----------|--------|-------------|
| `n` | 4096 | Degré du polynôme (puissance de 2). Donne 2048 slots batch. |
| `t` | 65537 | Module en clair — premier de Fermat (2^16+1), NTT-friendly. |
| `sec` | 128 | Niveau de sécurité cible en bits. |

---


## Installation

### Lancer le script d'installation

```bash
bash install.sh
```

Le script installe automatiquement :
- `g++` et `python3-dev` (compilation de Pyfhel, nécessite sudo)
- `pip` si absent
- `numpy`, `pygeohash`, `datasketch`, `pyfhel`

---

## Utilisation

```bash
# Lancement avec les paramètres par défaut (toutes les trajectoires)
python3 src/encrypt.py

# Test rapide sur un sous-ensemble
python3 src/encrypt.py --limit 50

# Toutes les options
python3 src/encrypt.py \
    --limit 100 \              # nombre max de trajectoires à traiter (défaut : toutes)
    --geohash-precision 6 \    # précision des cellules géographiques (1–12)
    --num-perm 128 \           # nombre de permutations MinHash
    --bfv-n 4096 \             # degré du polynôme BFV
    --bfv-t 65537 \            # module en clair BFV
    --bfv-sec 128              # niveau de sécurité
```

### Fichiers produits

Les fichiers sont générés automatiquement dans `src/output/` :

| Fichier | Contenu | Destinataire |
|---------|---------|--------------|
| `encrypted_signatures.pkl` | `{ traj_id → bytes du chiffré }` | Serveur |
| `public_key.pkl` | Clé publique BFV | Serveur |
| `context.pkl` | Paramètres du contexte BFV | Serveur |
| `secret_key.pkl` | **Clé secrète BFV** | Client uniquement — ne pas transmettre |

---

## Clustering (cluster.py)

`cluster.py` tourne côté **serveur** : il charge les signatures chiffrées et le contexte BFV pour calculer les similarités de manière homomorphe.

### Pipeline

| Étape | Description |
|-------|-------------|
| 1 | Chargement du contexte BFV + clé publique + signatures chiffrées |
| 2 | LSH par bandes : identifie les paires candidates (b bandes × r lignes) |
| 3 | Calcul BFV de la similarité Jaccard pour chaque paire candidate |
| 4 | Regroupement en clusters par seuil (union-find) |
| 5 | Sauvegarde de `clusters.pkl` : `{ trajectory_id → cluster_id }` |

### Opérations BFV utilisées

```
diff    = ctxt_A - ctxt_B       # soustraction homomorphe (sans bruit)
diff_sq = diff × diff           # 1 multiplication BFV (~17 bits de bruit)
```

Similarité Jaccard = `#{positions où diff² = 0} / num_perm`.  
La formule exacte `1 - (x-y)^(t-1)` nécessiterait 16 squarings (budget ~86 bits dépassé) — `(x-y)^2 = 0` est un test d'égalité exact car `t` est premier.

### Lancement

```bash
# Après encrypt.py, avec les paramètres par défaut
python3 src/cluster.py

# Options disponibles
python3 src/cluster.py \
    --b 16 \            # nombre de bandes LSH
    --r 8 \             # lignes par bande (b × r = num_perm)
    --threshold 0.5 \   # seuil de similarité Jaccard [0, 1]
    --num-perm 128      # taille de la signature (doit correspondre à encrypt.py)
```

### Fichier produit

| Fichier | Contenu |
|---------|---------|
| `src/output/clusters.pkl` | `{ trajectory_id → cluster_id }` (entiers consécutifs) |

---

## Ordre d'exécution

```bash
bash install.sh                          # 1. installer les dépendances (une seule fois)
python3 src/encrypt.py --limit 100       # 2. chiffrer les trajectoires
python3 src/cluster.py                   # 3. calculer les clusters
```

---

## Structure du projet

```
CryptTraject/
├── install.sh          # script d'installation des dépendances
├── README.md           # ce fichier
└── src/
    ├── encrypt.py      # chiffrement MinHash + BFV
    ├── cluster.py      # clustering LSH homomorphe
    └── dataset/
        └── Geolife Trajectories 1.3/
```

---

## Dépendances Python

| Paquet | Rôle |
|--------|------|
| `pyfhel` | Chiffrement homomorphe BFV (wrapper Python de Microsoft SEAL) |
| `datasketch` | Calcul des signatures MinHash |
| `pygeohash` | Encodage des coordonnées GPS en cellules geohash |
| `numpy` | Manipulation des vecteurs de signatures |
