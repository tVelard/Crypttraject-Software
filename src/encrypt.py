"""
encrypt.py — MinHash + BFV encryption pipeline for GPS trajectories (Geolife).

BFV Parameters:
  n = 4096   — Polynomial degree (power of 2). Yields n/2 = 2048 batching slots,
               more than enough for 128 permutations.
  t = 65537  — Plaintext modulus (Fermat prime 2^16+1, NTT-friendly).
               uint64 MinHash values are reduced mod t before encryption;
               strict equality is preserved → Jaccard estimation remains accurate.
  sec = 128  — Target security level in bits.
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

DATASET_DIR = Path(__file__).parent / "dataset" / "Geolife Trajectories 1.3" / "Data"
OUTPUT_DIR  = Path(__file__).parent / "output"

BFV_T = 65537


# ---------------------------------------------------------------------------
# Step 1 — Parse Geolife Dataset
# ---------------------------------------------------------------------------

def iter_trajectories(
    dataset_dir: Path = DATASET_DIR,
) -> Generator[Tuple[str, List[Tuple[float, float]]], None, None]:
    """
    Parses .plt files to generate (traj_id, points) pairs.
    Format: 6 header lines, followed by: lat, lon, 0, alt, date_num, date, time
    traj_id format: "<user_id>/<file_name>"
    """
    if not dataset_dir.exists():
        raise FileNotFoundError(f"Dataset not found: {dataset_dir}")

    for plt_file in sorted(dataset_dir.rglob("*.plt")):
        user_id = plt_file.parts[-3]
        traj_id = f"{user_id}/{plt_file.stem}"
        points: List[Tuple[float, float]] = []

        with open(plt_file) as f:
            for i, line in enumerate(f):
                if i < 6:          
                    continue
                parts = line.split(",")
                try:
                    points.append((float(parts[0]), float(parts[1])))
                except (ValueError, IndexError):
                    pass

        if points:
            yield traj_id, points


# ---------------------------------------------------------------------------
# Step 2 — Convert to Geohash Cell Set
# ---------------------------------------------------------------------------

def to_geohash_set(points: List[Tuple[float, float]], precision: int = 6) -> Set[str]:
    """Converts a list of (lat, lon) points into a unique set of geohash cells."""
    cells: Set[str] = set()
    for lat, lon in points:
        try:
            cells.add(pgh.encode(lat, lon, precision=precision))
        except Exception:
            pass
    return cells


# ---------------------------------------------------------------------------
# Step 3 — Compute MinHash Signatures
# ---------------------------------------------------------------------------

def compute_minhash(cells: Set[str], num_perm: int = 128) -> np.ndarray:
    """
    Returns the MinHash signature as a uint64 numpy array.
    num_perm controls Jaccard estimation accuracy: error ≈ 1/sqrt(num_perm).
    """
    m = MinHash(num_perm=num_perm)
    for cell in cells:
        m.update(cell.encode("utf-8"))
    return m.hashvalues.copy()


# ---------------------------------------------------------------------------
# Step 4 — BFV Encryption
# ---------------------------------------------------------------------------

def init_bfv(n: int = 4096, t: int = BFV_T, sec: int = 128) -> Pyfhel:
    """
    Initializes the BFV context.
    Reuses existing keys in OUTPUT_DIR to maintain signature compatibility.
    Otherwise, generates and saves a new key pair.
    """
    HE = Pyfhel()
    ctx_path = OUTPUT_DIR / "context.pkl"
    pk_path  = OUTPUT_DIR / "public_key.pkl"
    sk_path  = OUTPUT_DIR / "secret_key.pkl"

    if ctx_path.exists() and pk_path.exists() and sk_path.exists():
        log.info("Existing BFV keys detected — reusing to maintain compatibility.")
        with open(ctx_path, "rb") as f:
            HE.from_bytes_context(pickle.load(f))
        with open(pk_path, "rb") as f:
            HE.from_bytes_public_key(pickle.load(f))
        with open(sk_path, "rb") as f:
            HE.from_bytes_secret_key(pickle.load(f))
    else:
        log.info("Initializing BFV context (n=%d, t=%d, sec=%d)...", n, t, sec)
        HE.contextGen(scheme="bfv", n=n, t=t, sec=sec)
        HE.keyGen()
        log.info("New BFV keys generated.")

    return HE


def encrypt_signature(HE: Pyfhel, hashvalues: np.ndarray) -> bytes:
    """
    Encrypts a MinHash vector using BFV and returns ciphertext bytes.
    Applies modulo t reduction and batch encodes all values into a single ciphertext.
    """
    plaintext_values = (hashvalues % BFV_T).astype(np.int64)
    ctxt: PyCtxt = HE.encryptInt(plaintext_values)
    return ctxt.to_bytes()


# ---------------------------------------------------------------------------
# Step 5 — Save Outputs
# ---------------------------------------------------------------------------

def save_outputs(encrypted: Dict[str, bytes], plain_signatures: Dict[str, np.ndarray], HE: Pyfhel, out_dir: Path) -> None:
    """
    Saves ciphertexts and BFV artifacts.

      bfv_signatures.pkl   — {traj_id: ciphertext bytes}
      public_key.pkl       — Public key (Share with server)
      context.pkl          — Parameters (Share with server)
      secret_key.pkl       — Secret key (KEEP CLIENT-SIDE ONLY)
    """
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(out_dir / "bfv_signatures.pkl", "wb") as f:
        pickle.dump(encrypted, f)
    log.info("Saved %d encrypted signatures to %s", len(encrypted), out_dir.name)

    with open(out_dir / "public_key.pkl", "wb") as f:
        pickle.dump(HE.to_bytes_public_key(), f)

    with open(out_dir / "context.pkl", "wb") as f:
        pickle.dump(HE.to_bytes_context(), f)

    with open(out_dir / "secret_key.pkl", "wb") as f:
        pickle.dump(HE.to_bytes_secret_key(), f)

    with open(out_dir / "plain_signatures.pkl", "wb") as f:
        pickle.dump(plain_signatures, f)

    log.info("Keys and context saved successfully.")
    log.warning("WARNING: secret_key.pkl contains the private key. Do not transmit to the server in production.")


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Encrypts Geolife MinHash signatures using BFV.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--geohash-precision", type=int, default=6, metavar="P",
                        help="Geohash precision (1-12). 6 is ~1.2 km.")
    parser.add_argument("--num-perm", type=int, default=128, metavar="N",
                        help="Number of MinHash permutations.")
    parser.add_argument("--bfv-n", type=int, default=4096)
    parser.add_argument("--bfv-t", type=int, default=BFV_T)
    parser.add_argument("--bfv-sec", type=int, default=128)
    parser.add_argument("--limit", type=int, default=None, metavar="N",
                        help="Max number of trajectories to process (default: all).")
    args = parser.parse_args()

    if not (1 <= args.geohash_precision <= 12):
        log.error("--geohash-precision must be between 1 and 12.")
        sys.exit(1)
    if args.num_perm > args.bfv_n // 2:
        log.error("--num-perm (%d) exceeds available BFV batching slots (%d).",
                  args.num_perm, args.bfv_n // 2)
        sys.exit(1)

    limit_msg = f"{args.limit} trajectories" if args.limit else "all trajectories"
    log.info("Reading dataset from %s (%s)", DATASET_DIR.name, limit_msg)
    signatures: Dict[str, np.ndarray] = {}
    
    for traj_id, points in iter_trajectories():
        if args.limit and len(signatures) >= args.limit:
            break
        cells = to_geohash_set(points, precision=args.geohash_precision)
        if cells:
            signatures[traj_id] = compute_minhash(cells, num_perm=args.num_perm)

    log.info("Computed %d MinHash signatures.", len(signatures))

    try:
        HE = init_bfv(n=args.bfv_n, t=args.bfv_t, sec=args.bfv_sec)
    except Exception as e:
        log.error("BFV Initialization failed: %s", e)
        sys.exit(1)

    encrypted: Dict[str, bytes] = {}
    for traj_id, hashvalues in signatures.items():
        try:
            encrypted[traj_id] = encrypt_signature(HE, hashvalues)
        except Exception as e:
            log.warning("Encryption failed for %s: %s", traj_id, e)

    log.info("Successfully encrypted %d/%d trajectories.", len(encrypted), len(signatures))

    save_outputs(encrypted, signatures, HE, OUTPUT_DIR)
    log.info("Pipeline completed successfully.")


if __name__ == "__main__":
    main()