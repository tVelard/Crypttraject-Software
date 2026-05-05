# CryptTraject

Pipeline clustering de trajectoire sur données chiffrées !
Les trajectoires utilisées proviennent du dataset [GeoLife de Microsoft](https://www.microsoft.com/en-us/download/details.aspx?id=52367).
Chaque trajectoire est convertie en signature MinHash puis chiffrée avec le schéma **BFV** via [Pyfhel](https://github.com/ibarrond/Pyfhel), permettant des calculs de similarité sans jamais exposer les données brutes.


---


## Workflow

```
   Fichiers .plt (Dataset Geolife)
                │
                ▼
       Points GPS (lat, lon)
                │
                ▼
    Ensemble de cellules geohash 
                │
                ▼
         Signature minHash
         │               │
         │               ▼
         │     Chiffrement homomorphe (BFV)
         │               │
         ▼               ▼
      Clustering avec minHash
         │               │
         ▼               ▼
      Fichiers .pkl de sortie
         │               │
         ▼               ▼
    Déchiffrement et comparaison
```

### Pourquoi BFV ?

- **BFV** (Brakerski-Fan-Vercauteren) opère sur des **entiers exacts** dans Z_t, ce qui est naturel pour des signatures MinHash.
- Son encodage **batch (SIMD)** empaquette toute la signature (128 valeurs) dans un seul chiffré.
- Contrairement à CKKS (nombres approchés), BFV préserve l'**égalité exacte** des valeurs, indispensable pour l'estimation Jaccard côté serveur.

| Paramètre | Valeur | Explication |
|-----------|--------|-------------|
| `n` | 4096 | Détermine la taille des textes chiffrés et le budget de bruit. Donne 2048 slots batch, et impact la latence.  |
| `t` | 65537 | Modulo du text clair, premier de Fermat (2^16+1). |
| `sec` | 128 | Standard cryptographique pour la sécurité du chiffrement. |

---


## Installation

### Lancer le script d'installation

```bash
bash install.sh
```

Le script installe automatiquement :
- `g++` et `python3-dev` (compilation de Pyfhel, nécessite sudo)
- `pip` si absent
- `numpy`, `pygeohash`, `datasketch`, `pyfhel`, `flask`, `scikit-learn


---


## Utilisation

```bash
# Lancer l'interface visuelle sur http://localhost:5000
python3 src/app.py

# Pour une utilisation manuelle, --limit largement recommendé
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
| `context.pkl` | Paramètres du contexte BFV | Serveur |
| `public_key.pkl` | **Clé publique BFV** | Serveur |
| `secret_key.pkl` | **Clé privée BFV** | Client |
| `bfv_signatures.pkl` | Signature chiffré | Serveur |
| `plain_signatures.pkl` | Signature non chiffré | Serveur |
| `clusters_bfv.pkl` | Data clusterisée | Serveur |
| `clusters_plain.pkl` | Data clusterisée | Serveur |
| `metrics.json` | Metrics de similarité de clustering | Serveur |


---


## Clustering (cluster.py)

`cluster_plain.py` et `cluster_bfv.py` tournent côté **serveur** : il charge les signatures et le contexte BFV pour clusteriser les trajectoires via minHash.

### Pipeline

Le script exécute le clustering en combinant un filtrage rapide (LSH) et un calcul de similarité sécurisé (BFV) pour minimiser la charge de calcul homomorphe.

| Étape | Action | Explication Technique |
|-------|--------|-----------------------|
| **1** | **Initialisation cryptographique** | Chargement du contexte BFV, de la clé publique et des signatures chiffrées. Le serveur n'a pas accès à la clé secrète. |
| **2** | **Filtrage LSH (Locality-Sensitive Hashing)** | Découpage des signatures en **$b$ bandes** de **$r$ lignes**. Seules les trajectoires ayant au moins une bande parfaitement identique sont conservées comme "candidates". |
| **3** | **Calcul de similarité** | Pour chaque paire candidate, évaluation homomorphe de la distance : `diff_sq = (A - B)²`. On utilise un seul carré pour préserver le budget de bruit BFV (~86 bits), car $(A-B)^2 = 0$ suffit comme test d'égalité exact. |
| **4** | **Regroupement par seuil** | Calcul de la similarité de Jaccard à partir des égalités trouvées. Si la similarité dépasse le `threshold`, les trajectoires sont fusionnées dans le même cluster via l'algorithme **Union-Find**. |
| **5** | **Exportation des résultats** | Sauvegarde de l'assignation finale dans `output/clusters_bfv.pkl` et `output/clusters_plain.pkl` sous la forme `{ trajectory_id → cluster_id }`. |

### Opérations BFV utilisées

```
diff    = ctxt_A - ctxt_B       # soustraction homomorphe (0 bit de bruit)
diff_sq = diff × diff           # 1 multiplication BFV (~17 bits de bruit)
```

Similarité Jaccard = `#{positions où diff² = 0} / num_perm`.  
La formule exacte `1 - (x-y)^(t-1)` nécessiterait 16 squarings (car t = 2^16+1), dépassant le budget bruit de ~86 bits. `(x-y)^2 = 0` est à la place un test d'égalité exact car `t` est premier.

### Lancement

```bash
# A utilisé après encrypt.py
python3 src/cluster_bfv.py \
    --b 16 \            # nombre de bandes LSH
    --r 8 \             # lignes par bande (b × r = num_perm)
    --threshold 0.5 \   # seuil de similarité Jaccard [0, 1]
    --num-perm 128      # taille de la signature (doit correspondre à encrypt.py)
```

### Fichier produit

| Fichier | Contenu |
|---------|---------|
| `src/output/clusters_bfv.pkl` | `{ trajectory_id → cluster_id }` (entiers consécutifs) |
| `src/output/clusters_plain.pkl` | `{ trajectory_id → cluster_id }` (entiers consécutifs) |
| `src/output/metrics.json` | `{"ari_score": x, "nmi_score": y}` (score ARI et NMI) |


---


## Structure du projet

```
CryptTraject/
├── install.sh              # script d'installation des dépendances
├── README.md               # ce fichier
└── src/
    ├── encrypt.py          # chiffrement MinHash puis clair et BFV
    ├── cluster_bfv.py      # clustering sur les données chiffrées
    ├── cluster_plain.py    # clustering sur les données en clair
    ├── evaluate.py         # comparaison des résultats avec métriques ARI et NMI
    ├── app.py              # Serveur Web
    ├── output/             # fichiers temporaires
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
| `flask` | Hébergement du site web |
| `scikit-learn` | Calculs des métrics ARI et NMI |
