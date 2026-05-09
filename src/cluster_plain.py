"""
cluster_plain.py — LSH Clustering on PLAINTEXT MinHash signatures (Baseline).
"""
import argparse, pickle, sys, time
from pathlib import Path
from collections import defaultdict
from itertools import combinations
import numpy as np

class UnionFind:
    def __init__(self, elements):
        self.parent = {e: e for e in elements}
    def find(self, x):
        if self.parent[x] != x: self.parent[x] = self.find(self.parent[x])
        return self.parent[x]
    def union(self, x, y):
        self.parent[self.find(x)] = self.find(y)

def main():
    parser = argparse.ArgumentParser(
        description="LSH Clustering on PLAINTEXT MinHash signatures."
    )
    parser.add_argument("--b", type=int, default=16)
    parser.add_argument("--r", type=int, default=8)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--num-perm", type=int, default=128)
    args = parser.parse_args()

    out_dir = Path(__file__).parent / "output"
    
    # 1. Load plaintext signatures
    with open(out_dir / "plain_signatures.pkl", "rb") as f:
        signatures = pickle.load(f)
    ids = list(signatures.keys())

    # 2. LSH (Fast Filtering)
    band_buckets = defaultdict(list)
    for traj_id, sig in signatures.items():
        for b_idx in range(args.b):
            band_vals = tuple(sig[b_idx * args.r:(b_idx + 1) * args.r])
            band_buckets[(b_idx, hash(band_vals))].append(traj_id)

    candidates = set()
    for traj_ids in band_buckets.values():
        if len(traj_ids) >= 2:
            for id_a, id_b in combinations(traj_ids, 2):
                candidates.add((min(id_a, id_b), max(id_a, id_b)))

    # 3. Exact Jaccard Calculation
    similarities = {}
    for id_a, id_b in candidates:
        matches = np.sum(signatures[id_a] == signatures[id_b])
        similarities[(id_a, id_b)] = matches / args.num_perm

    # 4. Clustering (Union-Find)
    uf = UnionFind(ids)
    for (id_a, id_b), sim in similarities.items():
        if sim >= args.threshold:
            uf.union(id_a, id_b)

    root_to_id = {}
    clusters = {}
    for traj_id in ids:
        root = uf.find(traj_id)
        if root not in root_to_id: root_to_id[root] = len(root_to_id)
        clusters[traj_id] = root_to_id[root]

    # 5. Save Outputs
    with open(out_dir / "clusters_plain.pkl", "wb") as f:
        pickle.dump(clusters, f)

if __name__ == "__main__":
    main()