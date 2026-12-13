FROM node:20-alpine AS ui-builder

WORKDIR /ui
COPY ui/package.json ui/package-lock.json ./
RUN npm ci
COPY ui/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

COPY requirements-linux.txt ./
RUN pip install --no-cache-dir -r requirements-linux.txt \
    && pip install --no-cache-dir --no-deps mt5linux==0.1.9

COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
COPY config ./config
COPY --from=ui-builder /ui/dist ./ui/dist

RUN mkdir -p /app/data/cache /app/logs

EXPOSE 8787

CMD ["python", "scripts/start_ops.py", "--host", "0.0.0.0", "--port", "8787"]
