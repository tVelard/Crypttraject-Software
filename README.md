# CryptTraject

Privacy-preserving clustering of GPS trajectories with homomorphic encryption. Each trajectory becomes a MinHash signature, encrypted with the **BFV** scheme ([Pyfhel](https://github.com/ibarrond/Pyfhel) / Microsoft SEAL). The server groups similar trajectories **without ever seeing the data or holding the secret key**.

This repository contains two generations of the project:

| Folder | What it is |
|---|---|
| root (`client/`, `server/`, `shared/`, `web/`…) | **CryptTraject Software**: client/server application with CLI, desktop GUI, REST server, landing page, Docker and packaged binaries |
| [`prototype/`](prototype/) | **Research prototype**: single-machine script pipeline that compares plaintext vs encrypted clustering (ARI / NMI metrics) |

## How it works

```mermaid
sequenceDiagram
    participant C as Client (CLI / GUI)<br/>holds the secret key
    participant S as Server (FastAPI)<br/>public key only
    Note over C: trajectories (.plt, GPX, CSV, GeoJSON)<br/>→ geohash cells → MinHash signature (128 values)<br/>→ BFV encryption (1 ciphertext per trajectory)
    C->>S: POST /session — BFV context + public key
    C->>S: POST /session/{id}/signatures — encrypted signatures
    C->>S: POST /session/{id}/cluster
    Note over S: for every pair (A, B):<br/>diff_sq = (enc(A) − enc(B))²<br/>homomorphic, no decryption possible
    C->>S: GET /session/{id}/results/{job}
    S-->>C: encrypted diff_sq for every pair
    Note over C: decrypt, Jaccard = share of zeros<br/>≥ threshold → same cluster (Union-Find)
    C->>S: DELETE /session/{id}
```

**Why BFV?** It works on exact integers mod `t`, which suits MinHash values. With `t = 65537` (prime), `(a − b)² = 0` is an exact equality test that costs a single multiplication, so it stays well within the noise budget. Batching packs the whole 128-value signature into one ciphertext (`n = 4096` gives 2048 slots).

| BFV parameter | Value | Role |
|---|---|---|
| `n` | 4096 | polynomial degree: ciphertext size, noise budget, 2048 batching slots |
| `t` | 65537 | plaintext modulus, Fermat prime 2¹⁶ + 1 |
| `sec` | 128 | security level in bits |

The server can add, subtract and multiply ciphertexts, but it cannot test whether a ciphertext encrypts 0 or compare two of them: that needs the secret key, which never leaves the client. In this version every pair is compared (O(n²)), so the protocol stays non-interactive.

## Dataset

The GeoLife dataset is **not included** in this repository. Download it from Microsoft:
**[GeoLife GPS Trajectories 1.3](https://www.microsoft.com/en-us/download/details.aspx?id=52367)**, then unzip it:

```bash
# for the software (any path works, pass it with --path)
unzip Geolife\ Trajectories\ 1.3.zip -d dataset/

# for the prototype (path expected by the scripts)
unzip Geolife\ Trajectories\ 1.3.zip -d prototype/src/dataset/
```

Both `dataset/` folders are git-ignored. The software also reads your own GPX, CSV or GeoJSON files.

## Repository layout

```
client/crypttraject_client/   client: CLI, Qt GUI (gui/), MinHash, BFV keys, encryption, decryption
  adapters/                   input formats (GeoLife .plt, GPX, CSV, GeoJSON) + feature extractors
server/crypttraject_server/   FastAPI server: sessions, homomorphic operations, REST API
shared/crypttraject_shared/   BFV parameters and wire format shared by client and server
web/                          landing page (React + Vite) with download links
docker/                       Dockerfiles, nginx and Caddy configuration
packaging/                    PyInstaller spec + Windows installer for the desktop binaries
.github/workflows/release.yml builds Windows, Linux and macOS binaries on every tag
deploy.sh                     one-command VPS deployment (Docker + Caddy, HTTPS)
prototype/                    research prototype (see below)
```

## Running the software

**Server + landing page** (Docker):

```bash
docker compose up --build        # API on http://localhost:8000 (docs: /docs), landing page on http://localhost:5173
```

**Client** (on the host, it needs a display and local files):

```bash
pip install -r requirements.txt && pip install -e .
crypttraject-gui                 # desktop app: configuration, run, map of clusters

crypttraject-client \
  --path "dataset/Geolife Trajectories 1.3/Data" \
  --limit 50 \
  --server http://localhost:8000 \
  --threshold 0.5                # Jaccard similarity threshold [0, 1]
```

Other options: `--format` (auto-detected), `--num-perm` (128), `--geohash-precision` (6), `--key-dir` to reuse a BFV session.

**Production on a VPS** (Caddy, automatic Let's Encrypt certificate):

```bash
cp .env.example .env             # SITE_ADDRESS=your domain or :80, ACME_EMAIL
./deploy.sh                      # installs Docker if needed, builds and starts docker-compose.prod.yml
```

Prebuilt desktop clients for Windows, Linux and macOS are attached to the GitHub releases.

## Research prototype

The [`prototype/`](prototype/) folder is the first version of the project. It runs on a single machine and exchanges data through `.pkl` files. It clusters the same trajectories **twice, in plaintext and encrypted**, and measures how far apart the results are.

```mermaid
flowchart TD
    D["GeoLife .plt files"] --> G["GPS points → geohash cells"]
    G --> M["MinHash signature"]
    M --> P["Plaintext clustering<br/>cluster_plain.py"]
    M --> E["BFV encryption<br/>encrypt.py"]
    E --> B["Encrypted clustering<br/>cluster_bfv.py: LSH + (A−B)²"]
    P --> V["evaluate.py<br/>ARI / NMI between the two"]
    B --> V
```

```bash
cd prototype
docker compose up --build        # web UI on http://localhost:5000

# or step by step (Python 3.11, pip install numpy pygeohash datasketch pyfhel flask scikit-learn)
python3 src/encrypt.py --limit 100 --geohash-precision 6 --num-perm 128
python3 src/cluster_bfv.py --b 16 --r 8 --threshold 0.5 --num-perm 128   # b × r = num-perm
python3 src/cluster_plain.py
python3 src/evaluate.py          # writes src/output/metrics.json
```

Generated files (keys, signatures, clusters, metrics) go to `prototype/src/output/`, which is git-ignored.

## Limitations

- O(n²) pairwise comparison on the server: no encrypted LSH filtering yet (it would need an interactive round with the client).
- Server sessions are kept in memory.
- The server only sees ciphertexts, but it does see how many trajectories are sent and when.
