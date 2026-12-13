FROM python:3.11-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src

COPY requirements-linux.txt ./
RUN pip install --no-cache-dir -r requirements-linux.txt

COPY pyproject.toml README.md ./
COPY src ./src
COPY scripts ./scripts
COPY config ./config
COPY ui/dist ./ui/dist

RUN mkdir -p /app/data/cache /app/logs

EXPOSE 8787

CMD ["python", "scripts/start_ops.py", "--host", "0.0.0.0", "--port", "8787"]
