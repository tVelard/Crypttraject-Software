FROM python:3.11-bookworm

# Build deps for Pyfhel (SEAL requires cmake + g++ + make)
RUN apt-get update && apt-get install -y --no-install-recommends \
    g++ \
    gcc \
    cmake \
    make \
    python3-dev \
    libssl-dev \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps (pyfhel compiles here — layer cached unless deps change)
RUN pip install --no-cache-dir \
    numpy \
    pygeohash \
    datasketch \
    pyfhel \
    flask \
    scikit-learn

# Copy source after deps so code changes don't bust the pip cache
COPY src/ ./src/

EXPOSE 5000

CMD ["python3", "src/app.py"]
