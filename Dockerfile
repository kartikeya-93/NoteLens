FROM python:3.13-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    NOTELENS_OCR_ENGINE=tesseract \
    PORT=8000

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY ml/requirements.txt ./ml/requirements.txt
COPY backend/requirements.txt backend/requirements-semantic.txt ./backend/
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: \
    -r backend/requirements.txt -r backend/requirements-semantic.txt

COPY backend/app ./backend/app
COPY frontend ./frontend
COPY ml/download_search_model.py ./ml/download_search_model.py

RUN useradd --create-home --uid 10001 notelens \
    && mkdir /app/results \
    && chown notelens:notelens /app/results
USER notelens

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
    CMD ["python", "-c", "from os import environ; from urllib.request import urlopen; urlopen('http://127.0.0.1:' + environ['PORT'] + '/healthz', timeout=3).close()"]
CMD ["sh", "-c", "exec python -m uvicorn backend.app.main:app --host 0.0.0.0 --port \"$PORT\""]
