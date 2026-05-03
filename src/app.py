"""
app.py — Interface web Flask pour le pipeline CryptTraject.

Lancement : python3 src/app.py
Puis ouvrir http://localhost:5000 dans un navigateur.
"""

import pickle
import subprocess
import sys
import time
import json
from pathlib import Path
from typing import Dict, Generator, List, Tuple
from sklearn.metrics import adjusted_rand_score

from flask import Flask, jsonify, render_template_string, request

app = Flask(__name__)

SRC_DIR     = Path(__file__).parent
DATASET_DIR = SRC_DIR / "dataset" / "Geolife Trajectories 1.3" / "Data"
OUTPUT_DIR  = SRC_DIR / "output"
ENCRYPT_PY  = SRC_DIR / "encrypt.py"
CLUSTER_BFV_PY  = SRC_DIR / "cluster_bfv.py"
CLUSTER_PLAIN_PY = SRC_DIR / "cluster_plain.py"
EVALUATE_PY = SRC_DIR / "evaluate.py"


# ---------------------------------------------------------------------------
# Lecture des .plt (même logique qu'encrypt.py)
# ---------------------------------------------------------------------------

def _iter_plt(limit: int) -> Generator[Tuple[str, List[Tuple[float, float]]], None, None]:
    if not DATASET_DIR.exists():
        return
    count = 0
    for plt_file in sorted(DATASET_DIR.rglob("*.plt")):
        if count >= limit:
            break
        user_id = plt_file.parts[-3]
        traj_id = f"{user_id}/{plt_file.stem}"
        points: List[Tuple[float, float]] = []
        with open(plt_file) as fh:
            for i, line in enumerate(fh):
                if i < 6:
                    continue
                parts = line.split(",")
                try:
                    points.append((float(parts[0]), float(parts[1])))
                except (ValueError, IndexError):
                    pass
        if points:
            yield traj_id, points
            count += 1


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/load", methods=["POST"])
def load_trajectories():
    """Lit les fichiers .plt bruts et retourne les trajectoires en GeoJSON."""
    body  = request.json or {}
    limit = max(1, int(body.get("limit", 50)))

    features = []
    for traj_id, pts in _iter_plt(limit):
        features.append({
            "type": "Feature",
            "geometry": {
                "type": "LineString",
                "coordinates": [[lon, lat] for lat, lon in pts],  # GeoJSON : [lon, lat]
            },
            "properties": {"id": traj_id},
        })

    return jsonify({
        "geojson": {"type": "FeatureCollection", "features": features},
        "count":   len(features),
    })


@app.route("/cluster", methods=["POST"])
def run_pipeline():
    """Lance encrypt.py puis cluster_bfv.py puis cluster_plain.py en sous-processus et retourne les clusters."""
    body      = request.json or {}
    limit     = max(1, int(body.get("limit", 50)))
    precision = max(1, min(12, int(body.get("precision", 6))))
    num_perm  = int(body.get("num_perm", 128))
    b         = int(body.get("b", 16))
    r         = int(body.get("r", 8))
    threshold = float(body.get("threshold", 0.5))

    logs: List[str] = []
    t0 = time.time()

    def _run(cmd: list, label: str) -> subprocess.CompletedProcess:
        res = subprocess.run(cmd, capture_output=True, text=True)
        logs.append(f"─── {label} ───")
        for line in (res.stderr or "").splitlines():
            logs.append(line)
        if res.stdout.strip():
            logs.append(res.stdout.strip())
        return res

    enc = _run([
        sys.executable, str(ENCRYPT_PY),
        "--limit",             str(limit),
        "--geohash-precision", str(precision),
        "--num-perm",          str(num_perm),
    ], "encrypt.py")

    t_enc = time.time()

    if enc.returncode != 0:
        return jsonify({"error": "encrypt.py a échoué", "logs": "\n".join(logs)}), 500

    clust_bfv = _run([
        sys.executable, str(CLUSTER_BFV_PY),
        "--b",          str(b),
        "--r",          str(r),
        "--threshold",  str(threshold),
        "--num-perm",   str(num_perm),
    ], "cluster_bfv.py")

    t_clust_bfv = time.time()

    clust_plain = _run([
        sys.executable, str(CLUSTER_PLAIN_PY), 
        "--b",          str(b), 
        "--r",          str(r),
        "--threshold",  str(threshold),
        "--num-perm",   str(num_perm)
    ], "cluster_plain.py")

    t_clust_plain = time.time() - t_clust_bfv
    t_clust_bfv -= t_enc
    t_enc -= t0
    t_total_plain = t_clust_plain
    t_total_bfv = t_enc + t_clust_bfv

    if clust_bfv.returncode != 0:
        return jsonify({"error": "cluster_bfv.py a échoué", "logs": "\n".join(logs)}), 500

    if clust_plain.returncode != 0:
        return jsonify({"error": "cluster_plain.py a échoué", "logs": "\n".join(logs)}), 500

    clusters_bfv_path = OUTPUT_DIR / "clusters_bfv.pkl"
    if not clusters_bfv_path.exists():
        return jsonify({"error": "clusters_bfv.pkl introuvable", "logs": "\n".join(logs)}), 500
    clusters_plain_path = OUTPUT_DIR / "clusters_plain.pkl"
    if not clusters_plain_path.exists():
        return jsonify({"error": "clusters_plain.pkl introuvable", "logs": "\n".join(logs)}), 500

    with open(clusters_bfv_path, "rb") as fh:
        clusters_bfv: Dict[str, int] = pickle.load(fh)
    with open(clusters_plain_path, "rb") as fh:
        clusters_plain: Dict[str, int] = pickle.load(fh)

    evaluate = _run([sys.executable, str(EVALUATE_PY)], "evaluate.py")

    if evaluate.returncode != 0:
        return jsonify({"error": "evaluate.py a échoué", "logs": "\n".join(logs)}), 500
    metrics_path = OUTPUT_DIR / "metrics.json"
    if not metrics_path.exists():
        return jsonify({"error": "metrics.json introuvable", "logs": "\n".join(logs)}), 500
    with open(metrics_path, "r") as fh:
        metrics = json.load(fh)

    return jsonify({
        "clusters_bfv":          clusters_bfv,
        "clusters_plain":        clusters_plain,
        "n_clusters_bfv":        len(set(clusters_bfv.values())),
        "n_clusters_plain":      len(set(clusters_plain.values())),
        "n_trajectories_bfv":    len(clusters_bfv),
        "n_trajectories_plain":  len(clusters_plain),
        "t_encrypt":             round(t_enc*1000, 0),
        "t_cluster_bfv":         round(t_clust_bfv*1000, 0),
        "t_cluster_plain":       round(t_clust_plain*1000, 0),
        "t_total_plain":         round(t_total_plain*1000, 0),
        "t_total_bfv":           round(t_total_bfv*1000, 0),
        "ari_score":             round(metrics["ari_score"]*100, 1),
        "nmi_score":             round(metrics["nmi_score"]*100, 1),
        "logs":                  "\n".join(logs),
    })


# ---------------------------------------------------------------------------
# Template HTML unique (Bootstrap 5 + Leaflet 1.9, tout en ligne)
# ---------------------------------------------------------------------------

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>CryptTraject</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">
<style>
  html, body { height: 100%; margin: 0; overflow: hidden; }
  .app-wrap  { display: flex; flex-direction: column; height: 100vh; }
  .app-body  { display: flex; flex: 1; overflow: hidden; }
  #sidebar {
    width: 285px; min-width: 285px; padding: 12px 14px;
    overflow-y: auto; background: #f8f9fa; border-right: 1px solid #dee2e6;
    font-size: 13px;
  }
  #map { flex: 1; }
  .sec-title {
    font-size: 10px; font-weight: 700; letter-spacing: .07em;
    text-transform: uppercase; color: #6c757d; margin-bottom: 8px;
  }
  .param-row { display: flex; justify-content: space-between; margin-bottom: 2px; }
  .param-val { font-weight: 600; color: #343a40; }
  input[type=range] { width: 100%; cursor: pointer; }
  .log-box {
    font-family: 'Courier New', monospace; font-size: 10.5px;
    max-height: 195px; overflow-y: auto;
    background: #1a1a2e; color: #a8d8ea;
    border-radius: 6px; padding: 8px 10px;
    white-space: pre-wrap; word-break: break-all;
  }
  .stat-row {
    display: flex; justify-content: space-between; align-items: center;
    padding: 3px 0; border-bottom: 1px dotted #dee2e6;
  }
  .stat-row:last-child { border-bottom: none; }
  .stat-val { font-weight: 700; color: #0d6efd; }
</style>
</head>
<body>
<div class="app-wrap">

  <nav class="navbar navbar-dark bg-dark px-3 py-2" style="flex-shrink:0">
    <span class="navbar-brand fw-bold mb-0">&#128272; CryptTraject</span>
    <span class="text-secondary" style="font-size:12px">BFV &middot; MinHash &middot; LSH</span>
  </nav>

  <div class="app-body">
    <div id="sidebar">

      <!-- Données -->
      <div class="mb-3">
        <div class="sec-title">Données</div>
        <div class="mb-2">
          <div class="param-row"><label for="limit">Trajectoires</label><span class="param-val" id="limit-val">50</span></div>
          <input type="range" id="limit" min="5" max="5000" step="5" value="50"
                 oninput="document.getElementById('limit-val').textContent=this.value">
        </div>
        <button id="btn-load" class="btn btn-outline-secondary btn-sm w-100">
          Charger les trajectoires
        </button>
      </div>

      <hr class="my-2">

      <!-- Chiffrement -->
      <div class="mb-3">
        <div class="sec-title">Chiffrement</div>
        <div class="mb-2">
          <div class="param-row"><label for="precision">Précision geohash</label><span class="param-val" id="precision-val">6</span></div>
          <input type="range" id="precision" min="4" max="9" value="6"
                 oninput="document.getElementById('precision-val').textContent=this.value">
        </div>
        <div class="mb-2">
          <div class="param-row"><label for="num_perm">Permutations MinHash</label><span class="param-val" id="num_perm-val">128</span></div>
          <input type="range" id="num_perm" min="32" max="256" step="32" value="128"
                 oninput="document.getElementById('num_perm-val').textContent=this.value; syncBR()">
        </div>
      </div>

      <hr class="my-2">

      <!-- Clustering -->
      <div class="mb-3">
        <div class="sec-title">Clustering</div>
        <div class="mb-2">
          <div class="param-row">
            <label for="r_rows">Lignes/bande (r)</label>
            <span class="param-val" id="r-val">8</span>
          </div>
          <input type="range" id="r_rows_slider" min="0" max="0" step="1" value="0">
        </div>
        <div class="mb-2">
          <div class="param-row">
            <label>Bandes LSH calculées (b)</label>
            <span class="param-val text-primary" id="b-val">16</span>
          </div>
        </div>
        <div class="mb-2">
          <div class="param-row">
            <label for="threshold">Seuil Jaccard</label>
            <span class="param-val" id="thr-val">0.50</span>
          </div>
          <input type="range" id="threshold" min="0.05" max="0.95" step="0.05" value="0.50"
                 oninput="document.getElementById('thr-val').textContent=parseFloat(this.value).toFixed(2)">
        </div>
        <button id="btn-cluster" class="btn btn-primary btn-sm w-100">
          Lancer le clustering
        </button>
      </div>

      <hr class="my-2">

      <!-- Résultats -->
      <div id="stats-box" class="mb-3" style="display:none">
        <div class="sec-title d-flex justify-content-between align-items-center">
          <span>Benchmark : Clair vs BFV</span>
        </div>
        
        <table class="table table-sm table-bordered mt-2 mb-0" style="font-size: 12px; text-align: center;">
          <thead class="table-dark">
            <tr>
              <th style="font-weight: 500;">Métrique</th>
              <th style="font-weight: 500;">En Clair</th>
              <th style="font-weight: 500;">BFV</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td class="text-start text-secondary">Clusters</td>
              <td id="s-clust-plain" class="fw-bold">—</td>
              <td id="s-clust-bfv" class="fw-bold">—</td>
            </tr>
            <tr>
              <td class="text-start text-secondary">Trajectoires</td>
              <td id="s-traj-plain" class="fw-bold">—</td>
              <td id="s-traj-bfv" class="fw-bold">—</td>
            </tr>
            <tr>
              <td class="text-start text-secondary">Temps encryption (ms)</td>
              <td class="fw-bold text-success">—</td>
              <td id="s-tenc" class="fw-bold text-danger">—</td>
            </tr>
            <tr>
              <td class="text-start text-secondary">Temps clustering (ms)</td>
              <td id="s-tplain" class="fw-bold text-success">—</td>
              <td id="s-tbfv" class="fw-bold text-danger">—</td>
            </tr>
            <tr>
              <td class="text-start text-secondary">Temps totale (ms)</td>
              <td id="s-ttot-plain" class="fw-bold text-success">—</td>
              <td id="s-ttot-bfv" class="fw-bold text-danger">—</td>
            </tr>
            <tr>
              <td class="text-start text-secondary">Précision ARI (%)</td>
              <td class="fw-bold text-success">100</td>
              <td id="s-ari-bfv" class="fw-bold text-danger">—</td>
            </tr>
            <tr>
              <td class="text-start text-secondary">Précision NMI (%)</td>
              <td class="fw-bold text-success">100</td>
              <td id="s-nmi-bfv" class="fw-bold text-danger">—</td>
            </tr>
          </tbody>
        </table>
      </div>

      <hr class="my-2">

      <!-- Logs -->
      <div>
        <div class="sec-title d-flex justify-content-between align-items-center">
          <span>Logs</span>
          <button class="btn btn-link btn-sm p-0" style="font-size:10px" onclick="clearLog()">effacer</button>
        </div>
        <div id="log-box" class="log-box">Prêt.</div>
      </div>

    </div><!-- /sidebar -->

    <div id="map"></div>
  </div>
</div><!-- /app-wrap -->

<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
// ── Carte ─────────────────────────────────────────────────────────────────────
const map = L.map('map', {center: [39.92, 116.40], zoom: 11});
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '&copy; <a href="https://openstreetmap.org">OpenStreetMap</a> contributors'
}).addTo(map);

// Création des 3 couches distinctes
const layerBrut  = L.layerGroup().addTo(map); // Affichée par défaut
const layerPlain = L.layerGroup();
const layerBFV   = L.layerGroup();

// En les passant comme premier argument (BaseLayers), Leaflet en fait des boutons radio
const baseMaps = {
  '<span style="color:#888">&#9644;</span>&nbsp;Données brutes': layerBrut,
  '<span style="color:#28a745">&#9644;</span>&nbsp;Clusters (En clair)': layerPlain,
  '<span style="color:#dc3545">&#9644;</span>&nbsp;Clusters (BFV)': layerBFV
};

L.control.layers(baseMaps, null, {collapsed: false}).addTo(map);

let geojsonCache = null;

// ── Utilitaires ───────────────────────────────────────────────────────────────
function appendLog(msg) {
  const box = document.getElementById('log-box');
  if (box.textContent.trim() === 'Prêt.') box.textContent = '';
  box.textContent += msg + '\\n';
  box.scrollTop = box.scrollHeight;
}
function clearLog() { document.getElementById('log-box').textContent = ''; }
// Variable globale pour stocker les diviseurs valides
let currentDivisors = [];

// Fonction pour recalculer les diviseurs quand num_perm change
function updateLSHParams() {
  const np = parseInt(document.getElementById('num_perm').value);
  
  // 1. Calculer tous les diviseurs possibles de num_perm
  currentDivisors = [];
  for(let i = 1; i <= np; i++) {
    if (np % i === 0) currentDivisors.push(i);
  }

  // 2. Mettre à jour le curseur de r
  const rSlider = document.getElementById('r_rows_slider');
  rSlider.max = currentDivisors.length - 1; // Le max est l'index du dernier diviseur

  // 3. Essayer de conserver la valeur de r précédente (ou la plus proche)
  let oldR = parseInt(document.getElementById('r-val').textContent) || 8;
  let closestIndex = 0;
  let minDiff = Infinity;
  for (let i = 0; i < currentDivisors.length; i++) {
    let diff = Math.abs(currentDivisors[i] - oldR);
    if (diff < minDiff) {
      minDiff = diff;
      closestIndex = i;
    }
  }
  rSlider.value = closestIndex;

  // 4. Mettre à jour l'affichage
  syncBR();
}
// Fonction pour mettre à jour l'affichage de r et b
function syncBR() {
  const np = parseInt(document.getElementById('num_perm').value);
  const rIndex = parseInt(document.getElementById('r_rows_slider').value);
  
  // Récupérer la vraie valeur de r depuis notre tableau
  const r = currentDivisors[rIndex];
  const b = np / r; // Le calcul sera toujours un entier parfait
  
  document.getElementById('r-val').textContent = r;
  document.getElementById('b-val').textContent = b;
}

// Remplacer l'ancien écouteur de num_perm
document.getElementById('num_perm').oninput = function() {
  document.getElementById('num_perm-val').textContent = this.value;
  updateLSHParams();
};
// Ajouter l'écouteur sur le nouveau curseur r
document.getElementById('r_rows_slider').addEventListener('input', syncBR);

// Initialiser au chargement de la page
updateLSHParams();

function clusterColor(id) {
  const hue = (id * 137.508) % 360;
  return 'hsl(' + Math.round(hue) + ', 65%, 45%)';
}

function geoStyle(feat, clusters) {
  const cid = clusters ? clusters[feat.properties.id] : undefined;
  return { color: cid !== undefined ? clusterColor(cid) : '#888', weight: 1.8, opacity: 0.75 };
}

function addTooltip(feat, layer, clusters) {
  const cid = clusters ? clusters[feat.properties.id] : undefined;
  const tip = '<b>' + feat.properties.id + '</b>' + (cid !== undefined ? '<br>Cluster <b>' + cid + '</b>' : '');
  layer.bindTooltip(tip, {sticky: true});
}

// ── Charger les trajectoires ──────────────────────────────────────────────────
document.getElementById('btn-load').addEventListener('click', async () => {
  const btn = document.getElementById('btn-load');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Chargement…';

  const limit = parseInt(document.getElementById('limit').value);
  appendLog('[load] limit=' + limit + '…');

  try {
    const res  = await fetch('/load', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({limit})
    });
    const data = await res.json();
    if (!res.ok) { appendLog('[ERREUR] ' + (data.error || res.statusText)); return; }

    geojsonCache = data.geojson;
    
    // On nettoie toutes les couches
    layerBrut.clearLayers();
    layerPlain.clearLayers();
    layerBFV.clearLayers();

    // On remplit uniquement la couche brute
    L.geoJSON(geojsonCache, {
      style: feat => geoStyle(feat, null),
      onEachFeature: (feat, layer) => addTooltip(feat, layer, null)
    }).addTo(layerBrut);

    // On force l'affichage de la couche brute
    map.addLayer(layerBrut);

    if (data.count > 0) {
      map.fitBounds(L.geoJSON(geojsonCache).getBounds(), {padding: [30, 30]});
    }
    appendLog('[load] OK — ' + data.count + ' trajectoires chargées.');
  } catch (e) {
    appendLog('[ERREUR] ' + e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Charger les trajectoires';
  }
});

// ── Lancer le pipeline ────────────────────────────────────────────────────────
document.getElementById('btn-cluster').addEventListener('click', async () => {
  const b   = parseInt(document.getElementById('b-val').textContent);
  const r   = parseInt(document.getElementById('r-val').textContent);
  const np  = parseInt(document.getElementById('num_perm').value);

  if (b * r !== np) {
    appendLog('[ERREUR] b×r ≠ num_perm — erreur interne logicielle.');
    return;
  }

  const btn = document.getElementById('btn-cluster');
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Calcul en cours…';

  const params = {
    limit:     parseInt(document.getElementById('limit').value),
    precision: parseInt(document.getElementById('precision').value),
    num_perm: np, b, r,
    threshold: parseFloat(document.getElementById('threshold').value),
  };
  appendLog('[pipeline] ' + JSON.stringify(params));

  try {
    const res  = await fetch('/cluster', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(params)
    });
    const data = await res.json();
    if (data.logs) appendLog(data.logs);
    if (!res.ok) { appendLog('[ERREUR] ' + (data.error || res.statusText)); return; }

    // Charger le GeoJSON si pas encore fait (sécurité)
    if (!geojsonCache || geojsonCache.features.length === 0) {
      const lr = await fetch('/load', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({limit: params.limit})
      });
      const ld = await lr.json();
      geojsonCache = ld.geojson;
      layerBrut.clearLayers();
      L.geoJSON(geojsonCache, {
        style: feat => geoStyle(feat, null),
        onEachFeature: (feat, layer) => addTooltip(feat, layer, null)
      }).addTo(layerBrut);
    }

    // 1. Remplir la couche "En Clair"
    layerPlain.clearLayers();
    if (data.clusters_plain) {
      L.geoJSON(geojsonCache, {
        style: feat => geoStyle(feat, data.clusters_plain),
        onEachFeature: (feat, layer) => addTooltip(feat, layer, data.clusters_plain)
      }).addTo(layerPlain);
    }

    // 2. Remplir la couche "BFV"
    layerBFV.clearLayers();
    if (data.clusters_bfv) {
      L.geoJSON(geojsonCache, {
        style: feat => geoStyle(feat, data.clusters_bfv),
        onEachFeature: (feat, layer) => addTooltip(feat, layer, data.clusters_bfv)
      }).addTo(layerBFV);
    }

    // 3. Basculer automatiquement la vue sur les résultats BFV
    map.addLayer(layerBFV);
    map.removeLayer(layerBrut);
    map.removeLayer(layerPlain);

    // Mise à jour du tableau des stats
    document.getElementById('stats-box').style.display    = 'block';
    
    // Vérifiez bien que ces clés correspondent exactement à ce que renvoie votre Python !
    document.getElementById('s-traj-plain').textContent   = data.n_trajectories_plain;
    document.getElementById('s-traj-bfv').textContent     = data.n_trajectories_bfv;
    document.getElementById('s-clust-plain').textContent  = data.n_clusters_plain;
    document.getElementById('s-clust-bfv').textContent    = data.n_clusters_bfv;
    document.getElementById('s-tenc').textContent         = data.t_encrypt;
    document.getElementById('s-tplain').textContent       = data.t_cluster_plain;
    document.getElementById('s-tbfv').textContent         = data.t_cluster_bfv;
    document.getElementById('s-ttot-plain').textContent   = data.t_total_plain;
    document.getElementById('s-ttot-bfv').textContent     = data.t_total_bfv;
    document.getElementById('s-ari-bfv').textContent      = data.ari_score;
    document.getElementById('s-nmi-bfv').textContent      = data.nmi_score;
    
    appendLog('[pipeline] OK — Calcul terminé !');

  } catch (e) {
    appendLog('[ERREUR] ' + e.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Lancer le clustering';
  }
});
</script>
</body>
</html>"""


if __name__ == "__main__":
    app.run(debug=True, host="127.0.0.1", port=5000)
