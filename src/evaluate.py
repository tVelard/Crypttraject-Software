"""
evaluate.py — Script d'évaluation de la qualité du clustering chiffré.

Calcule l'Adjusted Rand Index (ARI) et la Normalized Mutual Information (NMI)
entre les clusters de référence (en clair) et les clusters générés sous BFV ou autre dans le future.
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
        print("[ERREUR] Fichiers introuvables.")
        print(f"Vérifiez que {bfv_path.name} et {plain_path.name} existent.")
        print("Avez-vous bien lancé cluster_bfv.py ET cluster_plain.py ?")
        sys.exit(1)

    # Chargement des résultats
    with open(bfv_path, "rb") as f:
        clusters_bfv = pickle.load(f)

    with open(plain_path, "rb") as f:
        clusters_plain = pickle.load(f)

    # Récupérer les identifiants de trajectoires communs aux deux fichiers
    common_ids = set(clusters_bfv.keys()).intersection(set(clusters_plain.keys()))

    if not common_ids:
        print("[ERREUR] Aucune trajectoire commune entre les deux fichiers.")
        sys.exit(1)

    # Aligner les labels pour la comparaison (même ordre pour les deux listes)
    labels_bfv = [clusters_bfv[tid] for tid in common_ids]
    labels_plain = [clusters_plain[tid] for tid in common_ids]

    # Calcul des métriques scientifiques
    ari_score = adjusted_rand_score(labels_plain, labels_bfv)
    nmi_score = normalized_mutual_info_score(labels_plain, labels_bfv)

    print("\n" + "="*40)
    print("   RÉSULTATS DE L'ÉVALUATION")
    print("="*40)
    print(f"Trajectoires comparées : {len(common_ids)}")
    print("-" * 40)
    # ARI : 1.0 = clustering identique, 0.0 = complètement aléatoire
    print(f"Adjusted Rand Index (ARI)  : {ari_score:.4f} (Max: 1.0)")
    # NMI : Métrique utilisée dans le papier de recherche (PPMinHash)
    print(f"Normalized Mutual Info (NMI): {nmi_score:.4f} (Max: 1.0)")
    print("="*40 + "\n")

    if ari_score == 1.0:
        print("[SUCCÈS] Le clustering chiffré BFV est 100% identique au clair !")
    elif ari_score > 0.95:
        print("[INFO] Très légères variations dues à la résolution du hachage/chiffrement.")
    else:
        print("[ATTENTION] Divergence notable. Vérifiez le budget de bruit BFV.")
    metrics = {
        "ari_score": ari_score,
        "nmi_score": nmi_score
    }
    
    with open(metrics_path, "w") as f:
        json.dump(metrics, f)
        
    print(f"[INFO] Scores sauvegardés dans {metrics_path.name}")

if __name__ == "__main__":
    main()