# syntax=docker/dockerfile:1
ARG WEB_SOURCE=web-build

FROM node:22-bookworm-slim AS web-build
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM scratch AS web-prebuilt
COPY web/dist /web/dist

FROM ${WEB_SOURCE} AS web-assets

FROM python:3.13-slim-bookworm AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates postgresql-client-15 tesseract-ocr tesseract-ocr-eng tesseract-ocr-fas \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 mirana \
    && useradd --uid 10001 --gid 10001 --create-home mirana \
    && install -d -o 10001 -g 10001 -m 0700 /var/lib/mirana/backups
WORKDIR /opt/mirana-app
COPY pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/pip \
    python -c 'import tomllib; print(*tomllib.load(open("pyproject.toml", "rb"))["project"]["dependencies"], sep="\n")' > /tmp/runtime-requirements.txt \
    && python -m pip install -r /tmp/runtime-requirements.txt \
    && rm /tmp/runtime-requirements.txt
COPY VERSION alembic.ini ./
COPY backend/app backend/app
COPY backend/migrations backend/migrations
RUN --mount=type=cache,target=/root/.cache/pip python -m pip install --no-deps .
COPY --from=web-assets /web/dist web/dist
USER 10001:10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--no-access-log"]

FROM caddy:2-alpine AS proxy
RUN mkdir -p /data /config && chown 10001:10001 /data /config
USER 10001:10001
