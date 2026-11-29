FROM node:22-bookworm-slim AS frontend
WORKDIR /build
COPY product/frontend/package.json product/frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY product/frontend/ ./
RUN npm run lint && npm run build

FROM python:3.12-slim
WORKDIR /app
ARG AIRR_BUILD_SHA
RUN test -n "$AIRR_BUILD_SHA"
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 AIRR_BUILD_SHA=${AIRR_BUILD_SHA}
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
LABEL org.opencontainers.image.revision=${AIRR_BUILD_SHA}
COPY product/pyproject.toml ./
COPY product/requirements.lock ./
COPY product/src/ ./src/
COPY product/alembic.ini ./
COPY product/alembic/ ./alembic/
COPY product/scripts/ ./scripts/
COPY --from=frontend /build/dist/ ./frontend/dist/
RUN pip install --no-cache-dir --require-hashes -r requirements.lock && pip install --no-deps --no-cache-dir . && useradd -u 10001 -m airr
USER 10001:10001
EXPOSE 8000
CMD ["uvicorn", "airr.asgi:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
