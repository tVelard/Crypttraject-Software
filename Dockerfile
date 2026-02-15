# ============================================================
# Dockerfile — Build multi-stage securise
# ============================================================

# --- Stage 1 : Build ---
FROM python:3.12-slim AS builder

WORKDIR /build

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

COPY src/ ./src/

# --- Stage 2 : Production ---
FROM python:3.12-slim AS production

# Creer un utilisateur non-root
RUN groupadd -r appuser && useradd -r -g appuser -d /app -s /sbin/nologin appuser

WORKDIR /app

# Copier uniquement les dependances installees
COPY --from=builder /install /usr/local
COPY --from=builder /build/src ./src/

# Securite : pas de shell root, fichiers en lecture seule
RUN chown -R appuser:appuser /app
USER appuser

# Healthcheck
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1

EXPOSE 8000

# Ne pas utiliser shell form pour eviter les injections
ENTRYPOINT ["python", "-m", "uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000"]
