# Base image: python:3.11-slim, pinned by its multi-arch OCI index digest
# resolved from Docker Hub on 2026-12-23.
FROM python:3.11-slim@sha256:d53230baf257e695b3d3096b8bfe47bb24ebde171eb74b9d3c5164cf017849cf

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Match the host UID/GID so bind-mounted ./data stays accessible without root.
ARG UID=1000
ARG GID=1000

RUN groupadd --gid "${GID}" polydae \
    && useradd --uid "${UID}" --gid "${GID}" --no-create-home --shell /usr/sbin/nologin polydae

COPY requirements.txt pyproject.toml ./
RUN pip install --no-cache-dir -r requirements.txt

# Application package, web UI assets, and data/config directories used by
# `docker compose run --rm api ...` targets (seed, eval, test).
COPY app ./app
COPY web ./web
COPY rules ./rules
COPY schemes ./schemes
COPY scripts ./scripts
COPY eval ./eval
COPY sources ./sources
COPY tests ./tests

# Root release/test assets needed by pytest (test_public_assets.py) and docs.
COPY LICENSE THIRD_PARTY_NOTICES .env.example .gitignore README.md ./
COPY docs ./docs

RUN mkdir -p /app/data && chown -R "${UID}:${GID}" /app

USER ${UID}:${GID}

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"]
