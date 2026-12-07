# Build from the repository root:  docker build -f server/Dockerfile .

# 1. The web app
FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# 2. The server, serving the API and the web app
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MEMBERS_DATA_DIR=/data \
    MEMBERS_WEB_DIR=/app/web

RUN useradd --system --uid 10001 --home-dir /app members
WORKDIR /app

COPY server/pyproject.toml server/README.md ./server/
COPY server/studioapps/members ./server/studioapps/members
RUN pip install --no-cache-dir ./server && mkdir -p /data && chown members /data
COPY --from=web /web/dist ./web

USER members
VOLUME ["/data"]
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s \
  CMD python -c "import os, urllib.request; b=(os.environ.get('STUDIO_BASE_PATH','/members') if os.environ.get('STUDIO_HUB') else os.environ.get('MEMBERS_BASE_PATH','/')).strip('/'); urllib.request.urlopen('http://127.0.0.1:8080/' + (b + '/' if b else '') + 'api/v1/health')"

CMD ["members", "serve", "--host", "0.0.0.0", "--port", "8080"]
