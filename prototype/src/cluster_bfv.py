"""
cluster_bfv.py — LSH Clustering on MinHash signatures, encrypted with BFV.

=== Server Context ===
The server holds: context.pkl, public_key.pkl, bfv_signatures.pkl, plain_signatures.pkl
The server DOES NOT hold the secret key.

Available BFV operations (without secret key):
  ✓ Ciphertext addition/subtraction
  ✓ Ciphertext multiplication (limited by noise budget ~86 bits)
  ✓ Ciphertext-plaintext multiplication (noise-free)
  ✗ Ciphertext comparison
  ✗ Zero-testing a ciphertext
  ✗ Conditional branching on ciphertext

=== BFV Equality Test ===
Theoretical formula: eq(x, y) = 1 - (x-y)^(t-1) mod t (Fermat's Little Theorem)
With t = 65537, t-1 = 65536 = 2^16 → Requires 16 successive squarings.
Noise budget for n=4096, t=65537, sec=128 is ~86 bits.
Each multiplication consumes ~17 bits → 16 mults = ~272 bits >> budget.

Chosen tradeoff: Compute (x-y)^2 (1 squaring, consumes ~17 bits of noise).
  - Equals 0 iff x = y in Z_t → Exact equality test.
  - Similarity score = Number of positions where diff^2 = 0, normalized by num_perm.

=== LSH and Zero-Testing ===
Band-based LSH requires checking if two encrypted bands are identical.
This requires zero-testing a ciphertext, which is impossible without the secret key.
In production, this zero-test would be delegated to the client (1 round-trip).
In this script, decryption is performed using the secret key loaded on the server 
for demonstration purposes only.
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
# Step 1 — Load BFV Context and Signatures
# ---------------------------------------------------------------------------

def load_bfv_context(out_dir: Path) -> Pyfhel:
    """Loads the BFV context and public key (server-side operations only)."""
    for fname in ("context.pkl", "public_key.pkl"):
        if not (out_dir / fname).exists():
            raise FileNotFoundError(
                f"{fname} not found in {out_dir} — please run encrypt.py first."
            )

    with open(out_dir / "context.pkl", "rb") as f:
        ctx_bytes = pickle.load(f)
    with open(out_dir / "public_key.pkl", "rb") as f:
        pk_bytes = pickle.load(f)

    HE = Pyfhel()
    HE.from_bytes_context(ctx_bytes)
    HE.from_bytes_public_key(pk_bytes)
    log.info("BFV context loaded (public key only).")
    return HE


def load_secret_key(HE: Pyfhel, out_dir: Path) -> None:
    """
    Loads the secret key for final decryption.
    NOTE: In production, this step is performed on the client side.
    The server sends ciphertexts to the client, which decrypts and returns cluster assignments.
    """
    sk_path = out_dir / "secret_key.pkl"
    if not sk_path.exists():
        raise FileNotFoundError(f"Secret key not found: {sk_path}")
    with open(sk_path, "rb") as f:
        sk_bytes = pickle.load(f)
    HE.from_bytes_secret_key(sk_bytes)
    log.info("Secret key loaded (for final decryption — client-side in production).")


def load_encrypted_signatures(out_dir: Path, HE: Pyfhel) -> Dict[str, PyCtxt]:
    """Deserializes encrypted signatures from bfv_signatures.pkl."""
    sig_path = out_dir / "bfv_signatures.pkl"
    if not sig_path.exists():
        raise FileNotFoundError(f"Signatures not found: {sig_path}")

    with open(sig_path, "rb") as f:
        raw: Dict[str, bytes] = pickle.load(f)

    signatures = {}
    for traj_id, ctxt_bytes in raw.items():
        ctxt = PyCtxt(pyfhel=HE)
        ctxt.from_bytes(ctxt_bytes)
        signatures[traj_id] = ctxt

    log.info("Loaded %d encrypted signatures.", len(signatures))
    return signatures


# ---------------------------------------------------------------------------
# Step 2 — Band-based LSH
# ---------------------------------------------------------------------------

def lsh_candidates(
    HE: Pyfhel,
    signatures: Dict[str, PyCtxt],
    b: int,
    r: int,
    num_perm: int,
) -> Set[Tuple[str, str]]:
    """
    Identifies candidate pairs using band-based LSH.

    Approach: Decrypt the signature and compute a hash per band (r consecutive values).
    Two trajectories are candidates if they share at least one identical band hash.

    Pure homomorphic note:
      The server can compute enc(diff_band) = ctxt_A - ctxt_B for each band,
      but cannot check if the result decrypts to 0 without the secret key.
      In an interactive protocol, the server sends enc(diff_band) to the client 
      who returns an encrypted equality bit (zero-test oracle).
      Here, decryption is done directly using the available secret key.
    """
    ids = list(signatures.keys())
    log.info("LSH: Computing bands for %d trajectories (b=%d, r=%d)...",
             len(ids), b, r)

    band_buckets: Dict[Tuple[int, int], List[str]] = defaultdict(list)
    for traj_id, ctxt in signatures.items():
        sig = HE.decryptInt(ctxt)[:num_perm]
        for b_idx in range(b):
            band_vals = tuple(sig[b_idx * r:(b_idx + 1) * r])
            band_key = (b_idx, hash(band_vals))
            band_buckets[band_key].append(traj_id)

    candidates: Set[Tuple[str, str]] = set()
    for traj_ids in band_buckets.values():
        if len(traj_ids) < 2:
            continue
        for id_a, id_b in combinations(traj_ids, 2):
            candidates.add((min(id_a, id_b), max(id_a, id_b)))

    n_pairs = len(ids) * (len(ids) - 1) // 2
    log.info("LSH: %d candidate pairs / %d total pairs (%.1f%% reduction).",
             len(candidates), n_pairs,
             100 * (1 - len(candidates) / max(n_pairs, 1)))
    return candidates


# ---------------------------------------------------------------------------
# Step 3 — Jaccard Similarity on Encrypted Signatures
# ---------------------------------------------------------------------------

def compute_jaccard_encrypted(
    HE: Pyfhel,
    ctxt_a: PyCtxt,
    ctxt_b: PyCtxt,
    num_perm: int,
) -> float:
    """
    Computes approximate Jaccard similarity between two encrypted signatures.

    BFV Pipeline:
      1. diff     = ctxt_a - ctxt_b   (Homomorphic subtraction, 0 noise cost)
      2. diff_sq  = diff * diff       (1 BFV multiplication, ~17 bits noise cost)
      3. Decrypt diff_sq              (Client-side in production)
      4. Jaccard  = #{i : diff_sq[i] == 0} / num_perm
    """
    diff = ctxt_a - ctxt_b         
    diff_sq = diff * diff          

    values = HE.decryptInt(diff_sq)
    matches = int(np.sum(values[:num_perm] == 0))
    return matches / num_perm


# ---------------------------------------------------------------------------
# Step 4 — Union-Find Clustering
# ---------------------------------------------------------------------------

class UnionFind:
    """Union-Find data structure with path compression for threshold clustering."""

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
    Groups similar trajectories using Union-Find.
    Two trajectories are in the same cluster if sim(A, B) >= threshold.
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
# Step 5 — Save Outputs
# ---------------------------------------------------------------------------

def save_clusters(clusters: Dict[str, int], out_dir: Path) -> None:
    path = out_dir / "clusters_bfv.pkl"
    with open(path, "wb") as f:
        pickle.dump(clusters, f)

    n_clusters = len(set(clusters.values()))
    log.info("Clusters saved to %s (%d trajectories, %d clusters)",
             path.name, len(clusters), n_clusters)


# ---------------------------------------------------------------------------
# Main Entry Point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="LSH Clustering on BFV-encrypted MinHash signatures.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--b", type=int, default=16,
                        help="Number of LSH bands.")
    parser.add_argument("--r", type=int, default=8,
                        help="Rows per band (b * r must equal num-perm).")
    parser.add_argument("--threshold", type=float, default=0.5,
                        help="Jaccard similarity threshold [0, 1].")
    parser.add_argument("--num-perm", type=int, default=128,
                        help="MinHash signature size (must match encrypt.py).")
    args = parser.parse_args()

    if args.b * args.r != args.num_perm:
        log.error("b (%d) * r (%d) = %d != num_perm (%d).",
                  args.b, args.r, args.b * args.r, args.num_perm)
        sys.exit(1)
    if not (0.0 <= args.threshold <= 1.0):
        log.error("--threshold must be in [0, 1].")
        sys.exit(1)

    out_dir = OUTPUT_DIR

    try:
        HE = load_bfv_context(out_dir)
        load_secret_key(HE, out_dir)
        signatures = load_encrypted_signatures(out_dir, HE)
    except FileNotFoundError as e:
        log.error("%s", e)
        sys.exit(1)

    ids = list(signatures.keys())
    if len(ids) < 2:
        log.error("At least 2 trajectories are required for clustering.")
        sys.exit(1)

    candidates = lsh_candidates(HE, signatures, b=args.b, r=args.r,
                                 num_perm=args.num_perm)

    log.info("Computing BFV similarities for %d candidate pairs...", len(candidates))
    similarities: Dict[Tuple[str, str], float] = {}
    for i, (id_a, id_b) in enumerate(candidates):
        if i % 100 == 0 and i > 0:
            log.info("  %d / %d pairs processed...", i, len(candidates))
        similarities[(id_a, id_b)] = compute_jaccard_encrypted(
            HE, signatures[id_a], signatures[id_b], args.num_perm
        )

    log.info("Similarities computed.")

    log.info("Clustering (threshold = %.2f)...", args.threshold)
    clusters = build_clusters(similarities, ids, threshold=args.threshold)
    log.info("Formed %d clusters for %d trajectories.",
             len(set(clusters.values())), len(ids))

    save_clusters(clusters, out_dir)
    log.info("Pipeline completed successfully.")


if __name__ == "__main__":
    main()