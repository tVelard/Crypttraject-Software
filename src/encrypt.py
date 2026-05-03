"""
encrypt.py — Pipeline MinHash + chiffrement BFV pour trajectoires GPS (Geolife).

Paramètres BFV :
  n = 4096   — degré du polynôme (puissance de 2). Donne n/2 = 2048 slots
               en mode batch, largement suffisant pour 128 perms.
  t = 65537  — module en clair (premier de Fermat 2^16+1, NTT-friendly).
               Les hashvalues uint64 de MinHash sont réduites mod t avant
               chiffrement ; l'égalité est préservée → estimation Jaccard OK.
  sec = 128  — niveau de sécurité cible en bits.
"""

import argparse
import logging
import pickle
import sys
from pathlib import Path
from typing import Dict, Generator, List, Set, Tuple

import numpy as np
import pygeohash as pgh
from datasketch import MinHash
from Pyfhel import Pyfhel, PyCtxt

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)

# Chemin du dataset
DATASET_DIR = Path(__file__).parent / "dataset" / "Geolife Trajectories 1.3" / "Data"
OUTPUT_DIR  = Path(__file__).parent / "output"

BFV_T = 65537


# ---------------------------------------------------------------------------
# Étape 1 — Lecture du dataset Geolife
# ---------------------------------------------------------------------------

def iter_trajectories(
    dataset_dir: Path = DATASET_DIR,
) -> Generator[Tuple[str, List[Tuple[float, float]]], None, None]:
    """
    Parcourt tous les fichiers .plt du dataset et génère (traj_id, points).

    Format .plt : 6 lignes d'en-tête fixes, puis une ligne par point :
      lat, lon, 0, altitude, date_num, date, heure
    traj_id = "utilisateur/nom_fichier", ex. "137/20110127215330".
    """
    if not dataset_dir.exists():
        raise FileNotFoundError(f"Dataset introuvable : {dataset_dir}")

    for plt_file in sorted(dataset_dir.rglob("*.plt")):
        user_id = plt_file.parts[-3]  # .../Data/<user>/Trajectory/<file>.plt
        traj_id = f"{user_id}/{plt_file.stem}"
        points: List[Tuple[float, float]] = []

        with open(plt_file) as f:
            for i, line in enumerate(f):
                if i < 6:          # ignorer les 6 lignes d'en-tête
                    continue
                parts = line.split(",")
                try:
                    points.append((float(parts[0]), float(parts[1])))
                except (ValueError, IndexError):
                    pass

        if points:
            yield traj_id, points


# ---------------------------------------------------------------------------
# Étape 2 — Conversion en ensemble de cellules geohash
# ---------------------------------------------------------------------------

def to_geohash_set(points: List[Tuple[float, float]], precision: int = 6) -> Set[str]:
    """
    Convertit une liste de points (lat, lon) en ensemble de cellules geohash.

    """
    cells: Set[str] = set()
    for lat, lon in points:
        try:
            cells.add(pgh.encode(lat, lon, precision=precision))
        except Exception:
            pass
    return cells


# ---------------------------------------------------------------------------
# Étape 3 — Calcul de la signature MinHash
# ---------------------------------------------------------------------------

def compute_minhash(cells: Set[str], num_perm: int = 128) -> np.ndarray:
    """
    Retourne la signature MinHash sous forme de tableau numpy uint64.

    num_perm contrôle la précision de l'estimation Jaccard : erreur ≈ 1/√num_perm.
    """
    m = MinHash(num_perm=num_perm)
    for cell in cells:
        m.update(cell.encode("utf-8"))
    return m.hashvalues.copy()


# ---------------------------------------------------------------------------
# Étape 4 — Chiffrement BFV
# ---------------------------------------------------------------------------

def init_bfv(n: int = 4096, t: int = BFV_T, sec: int = 128) -> Pyfhel:
    """
    Initialise le contexte BFV.

    Si des clés existent déjà dans OUTPUT_DIR, elles sont réutilisées — les
    signatures produites seront compatibles avec celles des runs précédentes.
    Sinon, une nouvelle paire de clés est générée et sauvegardée.
    """
    HE = Pyfhel()
    ctx_path = OUTPUT_DIR / "context.pkl"
    pk_path  = OUTPUT_DIR / "public_key.pkl"
    sk_path  = OUTPUT_DIR / "secret_key.pkl"

    if ctx_path.exists() and pk_path.exists() and sk_path.exists():
        log.info("Clés BFV existantes détectées — réutilisation (signatures compatibles).")
        with open(ctx_path, "rb") as f:
            HE.from_bytes_context(pickle.load(f))
        with open(pk_path, "rb") as f:
            HE.from_bytes_public_key(pickle.load(f))
        with open(sk_path, "rb") as f:
            HE.from_bytes_secret_key(pickle.load(f))
    else:
        log.info("Initialisation BFV (n=%d, t=%d, sec=%d)...", n, t, sec)
        HE.contextGen(scheme="bfv", n=n, t=t, sec=sec)
        HE.keyGen()
        log.info("Nouvelles clés BFV générées.")

    return HE


def encrypt_signature(HE: Pyfhel, hashvalues: np.ndarray) -> bytes:
    """
    Chiffre un vecteur MinHash en BFV et retourne les bytes du chiffré.

    Réduction mod t pour que les valeurs tiennent dans Z_t.
    L'encodage batch place toutes les valeurs dans un seul chiffré.
    """
    plaintext_values = (hashvalues % BFV_T).astype(np.int64)
    ctxt: PyCtxt = HE.encryptInt(plaintext_values)
    return ctxt.to_bytes()


# ---------------------------------------------------------------------------
# Étape 5 — Sauvegarde
# ---------------------------------------------------------------------------

def save_outputs(encrypted: Dict[str, bytes], plain_signatures: Dict[str, np.ndarray], HE: Pyfhel, out_dir: Path) -> None:
    """
    Sauvegarde les chiffrés et les artefacts BFV.

      bfv_signatures.pkl  — {traj_id: bytes du chiffré}
      public_key.pkl            — clé publique  (partager avec le serveur)
      context.pkl               — paramètres    (partager avec le serveur)
      secret_key.pkl            — clé secrète   (garder côté client)
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(out_dir / "bfv_signatures.pkl", "wb") as f:
        pickle.dump(encrypted, f)
    log.info("Signatures chiffrées (%d) → %s", len(encrypted), out_dir / "bfv_signatures.pkl")

    with open(out_dir / "public_key.pkl", "wb") as f:
        pickle.dump(HE.to_bytes_public_key(), f)

    with open(out_dir / "context.pkl", "wb") as f:
        pickle.dump(HE.to_bytes_context(), f)

    with open(out_dir / "secret_key.pkl", "wb") as f:
        pickle.dump(HE.to_bytes_secret_key(), f)

    with open(out_dir / "plain_signatures.pkl", "wb") as f:
        pickle.dump(plain_signatures, f)

    log.info("Clés et contexte sauvegardés dans %s", out_dir)
    log.warning("secret_key.pkl contient la clé privée — ne pas la transmettre au serveur.")


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Chiffre des signatures MinHash de trajectoires Geolife avec BFV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--geohash-precision", type=int, default=6, metavar="P",
                        help="Précision geohash (1–12). 6 ≈ 1,2 km.")
    parser.add_argument("--num-perm", type=int, default=128, metavar="N",
                        help="Nombre de permutations MinHash.")
    parser.add_argument("--bfv-n", type=int, default=4096)
    parser.add_argument("--bfv-t", type=int, default=BFV_T)
    parser.add_argument("--bfv-sec", type=int, default=128)
    parser.add_argument("--limit", type=int, default=None, metavar="N",
                        help="Nombre maximum de trajectoires à traiter (défaut : toutes).")
    args = parser.parse_args()

    if not (1 <= args.geohash_precision <= 12):
        log.error("--geohash-precision doit être entre 1 et 12.")
        sys.exit(1)
    if args.num_perm > args.bfv_n // 2:
        log.error("--num-perm (%d) dépasse les slots BFV disponibles (%d).",
                  args.num_perm, args.bfv_n // 2)
        sys.exit(1)

    # Étapes 1–3 : lecture + geohash + MinHash
    limit_msg = f"{args.limit} trajectoires" if args.limit else "toutes les trajectoires"
    log.info("Lecture du dataset depuis %s (%s)", DATASET_DIR, limit_msg)
    signatures: Dict[str, np.ndarray] = {}
    for traj_id, points in iter_trajectories():
        if args.limit and len(signatures) >= args.limit:
            break
        cells = to_geohash_set(points, precision=args.geohash_precision)
        if cells:
            signatures[traj_id] = compute_minhash(cells, num_perm=args.num_perm)

    log.info("%d signatures MinHash calculées.", len(signatures))

    # Étape 4 : chiffrement BFV
    try:
        HE = init_bfv(n=args.bfv_n, t=args.bfv_t, sec=args.bfv_sec)
    except Exception as e:
        log.error("Initialisation BFV échouée : %s", e)
        sys.exit(1)

    encrypted: Dict[str, bytes] = {}
    for traj_id, hashvalues in signatures.items():
        try:
            encrypted[traj_id] = encrypt_signature(HE, hashvalues)
        except Exception as e:
            log.warning("Chiffrement échoué pour %s : %s", traj_id, e)

    log.info("%d/%d trajectoires chiffrées.", len(encrypted), len(signatures))

    # Étape 5 : sauvegarde
    save_outputs(encrypted, signatures, HE, OUTPUT_DIR)
    log.info("Pipeline terminé.")


if __name__ == "__main__":
    main()
