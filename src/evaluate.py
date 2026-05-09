"""
evaluate.py — Clustering Quality Evaluation Script.

Computes Adjusted Rand Index (ARI) and Normalized Mutual Information (NMI)
to compare plaintext baseline clusters against BFV-encrypted clusters.
"""

import pickle
import sys
import json
from pathlib import Path
from sklearn.metrics import adjusted_rand_score, normalized_mutual_info_score

OUTPUT_DIR = Path(__file__).parent / "output"

def main():
    bfv_path = OUTPUT_DIR / "clusters_bfv.pkl"
    plain_path = OUTPUT_DIR / "clusters_plain.pkl"
    metrics_path = OUTPUT_DIR / "metrics.json"

    if not bfv_path.exists() or not plain_path.exists():
        print("[ERROR] Required files not found.")
        print(f"Ensure {bfv_path.name} and {plain_path.name} exist.")
        print("Did you run both cluster_bfv.py and cluster_plain.py?")
        sys.exit(1)

    # Load results
    with open(bfv_path, "rb") as f:
        clusters_bfv = pickle.load(f)

    with open(plain_path, "rb") as f:
        clusters_plain = pickle.load(f)

    # Extract common trajectory IDs present in both files
    common_ids = set(clusters_bfv.keys()).intersection(set(clusters_plain.keys()))

    if not common_ids:
        print("[ERROR] No common trajectories found between the two files.")
        sys.exit(1)

    # Align labels for accurate metric computation
    labels_bfv = [clusters_bfv[tid] for tid in common_ids]
    labels_plain = [clusters_plain[tid] for tid in common_ids]

    # Compute scientific metrics
    ari_score = adjusted_rand_score(labels_plain, labels_bfv)
    nmi_score = normalized_mutual_info_score(labels_plain, labels_bfv)

    print("\n" + "="*40)
    print("   EVALUATION RESULTS")
    print("="*40)
    print(f"Trajectories compared: {len(common_ids)}")
    print("-" * 40)
    # ARI: 1.0 = identical clustering, 0.0 = completely random
    print(f"Adjusted Rand Index (ARI)  : {ari_score:.4f} (Max: 1.0)")
    # NMI: Metric referenced in PPMinHash research paper
    print(f"Normalized Mutual Info (NMI): {nmi_score:.4f} (Max: 1.0)")
    print("="*40 + "\n")

    if ari_score == 1.0:
        print("[SUCCESS] BFV encrypted clustering is 100% identical to plaintext baseline!")
    elif ari_score > 0.95:
        print("[INFO] Minor variations detected (likely due to hashing/encryption precision).")
    else:
        print("[WARNING] Significant divergence detected. Verify BFV noise budget.")
        
    metrics = {
        "ari_score": ari_score,
        "nmi_score": nmi_score
    }
    
    with open(metrics_path, "w") as f:
        json.dump(metrics, f)
        
    print(f"[INFO] Metrics saved to {metrics_path.name}")

if __name__ == "__main__":
    main()