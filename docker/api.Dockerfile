# Saakshya API: FastAPI + the pipeline CLI. Build context is the repo root.
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/backend/.venv \
    PATH="/app/backend/.venv/bin:${PATH}"

# tesseract: OCR of the scanned synthetic policy PDF and a few RHP pages.
# libgl1 + libglib2.0-0: opencv, pulled in by rapidocr-onnxruntime (the second OCR engine).
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-hin libgl1 libglib2.0-0 \
    && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir uv==0.13.13 \
    && useradd --create-home --uid 10001 saakshya

WORKDIR /app/backend
# Dependencies first (cached unless the lock changes), then the project itself.
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/saakshya ./saakshya
RUN uv sync --frozen --no-dev

WORKDIR /app
COPY config ./config
COPY data ./data
COPY docker/entrypoint.sh /usr/local/bin/entrypoint.sh
RUN sed -i 's/\r$//' /usr/local/bin/entrypoint.sh && chmod +x /usr/local/bin/entrypoint.sh \
    && mkdir -p /app/storage && chown saakshya:saakshya /app/storage

# Run as an unprivileged user; it owns only the storage volume.
USER saakshya
WORKDIR /app/backend
EXPOSE 8000
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
