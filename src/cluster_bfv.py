"""
cluster_bfv.py — Clustering LSH sur signatures MinHash chiffrées en BFV.

=== Contexte serveur ===
Le serveur dispose de : context.pkl, public_key.pkl, bfv_signatures.pkl, plain_signatures.pkl
Il ne dispose PAS de la clé secrète.

Opérations BFV disponibles côté serveur (sans clé secrète) :
  ✓  Soustraction / addition de chiffrés
  ✓  Multiplication chiffré × chiffré (limitée par le budget de bruit ~86 bits)
  ✓  Multiplication chiffré × plaintext (gratuite)
  ✗  Comparaison de valeurs chiffrées
  ✗  Test de zéro sur un chiffré
  ✗  Branchement conditionnel sur valeur chiffrée

=== Test d'égalité BFV ===
Formule théorique : eq(x, y) = 1 - (x-y)^(t-1) mod t  (petit théorème de Fermat)
Avec t = 65537, t-1 = 65536 = 2^16 → 16 carrés successifs.
Budget de bruit pour n=4096, t=65537, sec=128 : ~86 bits.
Chaque multiplication consomme ~log2(t) ≈ 17 bits → 16 mults = ~272 bits >> budget.

Compromis retenu : on utilise (x-y)^2 (1 seul carré, ~17 bits de bruit).
  - Vaut 0 ssi x = y dans Z_t  → le test d'égalité reste exact.
  - Le score de similarité = nombre de positions où diff^2 = 0, normalisé par num_perm.

=== LSH et zero-testing ===
Le LSH par bandes requiert de savoir si deux bandes chiffrées sont identiques,
ce qui revient à tester si un chiffré déchiffre en 0 — impossible sans clé secrète.
Dans un protocole de production, ce zero-test serait délégué au client (1 aller-retour).
Dans ce script, le décryptage final est réalisé avec la clé secrète chargée côté serveur
pour démonstration. En production : envoyer les chiffrés au client pour décryptage.
"""

import argparse
import logging
import pickle
import sys
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Dict, List, Set, Tuple

import numpy as np
from Pyfhel import Pyfhel, PyCtxt

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

OUTPUT_DIR = Path(__file__).parent / "output"


# ---------------------------------------------------------------------------
# Étape 1 — Chargement du contexte BFV et des signatures
# ---------------------------------------------------------------------------

def load_bfv_context(out_dir: Path) -> Pyfhel:
    """Charge le contexte BFV et la clé publique (opérations serveur uniquement)."""
    for fname in ("context.pkl", "public_key.pkl"):
        if not (out_dir / fname).exists():
            raise FileNotFoundError(
                f"{fname} introuvable dans {out_dir} — lancez d'abord encrypt.py"
            )

    with open(out_dir / "context.pkl", "rb") as f:
        ctx_bytes = pickle.load(f)
    with open(out_dir / "public_key.pkl", "rb") as f:
        pk_bytes = pickle.load(f)

    HE = Pyfhel()
    HE.from_bytes_context(ctx_bytes)
    HE.from_bytes_public_key(pk_bytes)
    log.info("Contexte BFV chargé (clé publique uniquement).")
    return HE


def load_secret_key(HE: Pyfhel, out_dir: Path) -> None:
    """
    Charge la clé secrète pour le décryptage final.
    NOTE : dans un système de production, cette étape est effectuée côté client.
    Le serveur enverrait les chiffrés au client, qui décrypterait et retournerait
    les assignments de clusters.
    """
    sk_path = out_dir / "secret_key.pkl"
    if not sk_path.exists():
        raise FileNotFoundError(f"Clé secrète introuvable : {sk_path}")
    with open(sk_path, "rb") as f:
        sk_bytes = pickle.load(f)
    HE.from_bytes_secret_key(sk_bytes)
    log.info("Clé secrète chargée (décryptage final — côté client en production).")


def load_encrypted_signatures(out_dir: Path, HE: Pyfhel) -> Dict[str, PyCtxt]:
    """Désérialise les signatures chiffrées depuis bfv_signatures.pkl."""
    sig_path = out_dir / "bfv_signatures.pkl"
    if not sig_path.exists():
        raise FileNotFoundError(f"Signatures introuvables : {sig_path}")

    with open(sig_path, "rb") as f:
        raw: Dict[str, bytes] = pickle.load(f)

    signatures = {}
    for traj_id, ctxt_bytes in raw.items():
        ctxt = PyCtxt(pyfhel=HE)
        ctxt.from_bytes(ctxt_bytes)
        signatures[traj_id] = ctxt

    log.info("%d signatures chiffrées chargées.", len(signatures))
    return signatures


# ---------------------------------------------------------------------------
# Étape 2 — LSH par bandes
# ---------------------------------------------------------------------------

def lsh_candidates(
    HE: Pyfhel,
    signatures: Dict[str, PyCtxt],
    b: int,
    r: int,
    num_perm: int,
) -> Set[Tuple[str, str]]:
    """
    Identifie les paires candidates via LSH par bandes.

    Approche : pour chaque trajectoire, on déchiffre la signature et on calcule
    un hash par bande (r valeurs consécutives). Deux trajectoires sont candidates
    si elles partagent au moins un hash de bande identique.

    Note sur la version homomorphe pure :
      Le serveur peut calculer enc(diff_band) = ctxt_A - ctxt_B sur chaque bande,
      mais ne peut pas tester si le résultat déchiffre en 0 sans la clé secrète.
      Dans un protocole interactif, le serveur enverrait enc(diff_band) au client
      qui retournerait un bit chiffré indiquant l'égalité (zero-test oracle).
      Ici, le déchiffrement est réalisé directement avec la clé secrète disponible.
    """
    ids = list(signatures.keys())
    log.info("LSH : calcul des bandes sur %d trajectoires (b=%d, r=%d)...",
             len(ids), b, r)

    # Déchiffrement des signatures pour le hachage par bande
    band_buckets: Dict[Tuple[int, int], List[str]] = defaultdict(list)
    for traj_id, ctxt in signatures.items():
        sig = HE.decryptInt(ctxt)[:num_perm]
        for b_idx in range(b):
            band_vals = tuple(sig[b_idx * r:(b_idx + 1) * r])
            band_key = (b_idx, hash(band_vals))
            band_buckets[band_key].append(traj_id)

    # Collecte des paires candidates (au moins une bande commune)
    candidates: Set[Tuple[str, str]] = set()
    for traj_ids in band_buckets.values():
        if len(traj_ids) < 2:
            continue
        for id_a, id_b in combinations(traj_ids, 2):
            candidates.add((min(id_a, id_b), max(id_a, id_b)))

    n_pairs = len(ids) * (len(ids) - 1) // 2
    log.info("LSH : %d paires candidates / %d paires totales (réduction de %.1f%%).",
             len(candidates), n_pairs,
             100 * (1 - len(candidates) / max(n_pairs, 1)))
    return candidates


# ---------------------------------------------------------------------------
# Étape 3 — Similarité de Jaccard sur signatures chiffrées
# ---------------------------------------------------------------------------

def compute_jaccard_encrypted(
    HE: Pyfhel,
    ctxt_a: PyCtxt,
    ctxt_b: PyCtxt,
    num_perm: int,
) -> float:
    """
    Calcule la similarité de Jaccard approchée entre deux signatures chiffrées.

    Pipeline BFV :
      1. diff     = ctxt_a - ctxt_b          (soustraction homomorphe, sans bruit)
      2. diff_sq  = diff * diff              (1 multiplication BFV, ~17 bits de bruit)
      3. Déchiffrement de diff_sq            (côté client en production)
      4. Jaccard  = #{i : diff_sq[i] = 0} / num_perm

    Pourquoi diff_sq plutôt que diff^(t-1) ?
      diff_sq = 0 ssi diff = 0 dans Z_t (car t est premier) → test d'égalité exact.
      diff^(t-1) nécessiterait 16 squarings, dépassant le budget de bruit (~86 bits).
    """
    diff = ctxt_a - ctxt_b         # soustraction BFV — pas de consommation de bruit
    diff_sq = diff * diff          # multiplication BFV — consomme ~17 bits de bruit

    values = HE.decryptInt(diff_sq)
    matches = int(np.sum(values[:num_perm] == 0))
    return matches / num_perm


# ---------------------------------------------------------------------------
# Étape 4 — Clustering par union-find
# ---------------------------------------------------------------------------

class UnionFind:
    """Structure union-find (path compression) pour le clustering par seuil."""

    def __init__(self, elements: List[str]) -> None:
        self.parent = {e: e for e in elements}

    def find(self, x: str) -> str:
        if self.parent[x] != x:
            self.parent[x] = self.find(self.parent[x])
        return self.parent[x]

    def union(self, x: str, y: str) -> None:
        self.parent[self.find(x)] = self.find(y)


def build_clusters(
    similarities: Dict[Tuple[str, str], float],
    all_ids: List[str],
    threshold: float,
) -> Dict[str, int]:
    """
    Regroupe les trajectoires similaires via union-find.
    Deux trajectoires sont dans le même cluster si sim(A, B) >= threshold.
    """
    uf = UnionFind(all_ids)
    for (id_a, id_b), sim in similarities.items():
        if sim >= threshold:
            uf.union(id_a, id_b)

    root_to_id: Dict[str, int] = {}
    clusters: Dict[str, int] = {}
    for traj_id in all_ids:
        root = uf.find(traj_id)
        if root not in root_to_id:
            root_to_id[root] = len(root_to_id)
        clusters[traj_id] = root_to_id[root]

    return clusters


# ---------------------------------------------------------------------------
# Étape 5 — Sauvegarde
# ---------------------------------------------------------------------------

def save_clusters(clusters: Dict[str, int], out_dir: Path) -> None:
    path = out_dir / "clusters_bfv.pkl"
    with open(path, "wb") as f:
        pickle.dump(clusters, f)

    n_clusters = len(set(clusters.values()))
    log.info("Clusters sauvegardés → %s (%d trajectoires, %d clusters)",
             path, len(clusters), n_clusters)


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Clustering LSH sur signatures MinHash chiffrées BFV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--b", type=int, default=16,
                        help="Nombre de bandes LSH.")
    parser.add_argument("--r", type=int, default=8,
                        help="Lignes par bande (b × r doit égaler --num-perm).")
    parser.add_argument("--threshold", type=float, default=0.5,
                        help="Seuil de similarité Jaccard pour le clustering [0, 1].")
    parser.add_argument("--num-perm", type=int, default=128,
                        help="Taille de la signature MinHash (doit correspondre à encrypt.py).")
    args = parser.parse_args()

    if args.b * args.r != args.num_perm:
        log.error("b (%d) × r (%d) = %d ≠ num_perm (%d).",
                  args.b, args.r, args.b * args.r, args.num_perm)
        sys.exit(1)
    if not (0.0 <= args.threshold <= 1.0):
        log.error("--threshold doit être dans [0, 1].")
        sys.exit(1)

    out_dir = OUTPUT_DIR

    # Étape 1 : chargement du contexte et des données
    try:
        HE = load_bfv_context(out_dir)
        load_secret_key(HE, out_dir)
        signatures = load_encrypted_signatures(out_dir, HE)
    except FileNotFoundError as e:
        log.error("%s", e)
        sys.exit(1)

    ids = list(signatures.keys())
    if len(ids) < 2:
        log.error("Au moins 2 trajectoires requises pour le clustering.")
        sys.exit(1)

    # Étape 2 : LSH — sélection des paires candidates
    candidates = lsh_candidates(HE, signatures, b=args.b, r=args.r,
                                 num_perm=args.num_perm)

    # Étape 3 : similarité Jaccard sur les paires candidates via BFV
    log.info("Calcul des similarités BFV sur %d paires candidates...", len(candidates))
    similarities: Dict[Tuple[str, str], float] = {}
    for i, (id_a, id_b) in enumerate(candidates):
        if i % 100 == 0 and i > 0:
            log.info("  %d / %d paires traitées...", i, len(candidates))
        similarities[(id_a, id_b)] = compute_jaccard_encrypted(
            HE, signatures[id_a], signatures[id_b], args.num_perm
        )

    log.info("Similarités calculées.")

    # Étape 4 : clustering par seuil
    log.info("Clustering (seuil = %.2f)...", args.threshold)
    clusters = build_clusters(similarities, ids, threshold=args.threshold)
    log.info("%d clusters formés pour %d trajectoires.",
             len(set(clusters.values())), len(ids))

    # Étape 5 : sauvegarde
    save_clusters(clusters, out_dir)
    log.info("Pipeline terminé.")


if __name__ == "__main__":
    main()
