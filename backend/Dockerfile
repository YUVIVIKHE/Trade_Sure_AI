FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng tesseract-ocr-osd curl \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.lock .
RUN pip install -r requirements.lock
# the accurate English model used for cross-checking OCR, pinned by checksum
RUN mkdir tessdata && curl -sSfL -o tessdata/eng.traineddata \
      https://github.com/tesseract-ocr/tessdata_best/raw/4.1.0/eng.traineddata \
 && echo "8280aed0782fe27257a68ea10fe7ef324ca0f8d85bd2fd145d1c2b560bcb66ba  tessdata/eng.traineddata" | sha256sum -c -
COPY alembic.ini start.sh ./
COPY alembic ./alembic
COPY app ./app
RUN chmod 755 /app/start.sh && useradd --system --uid 10001 app && mkdir -p /data && chown app /data
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD curl -fsS http://127.0.0.1:8000/health/live || exit 1
CMD ["gunicorn", "app.main:app", "-k", "uvicorn.workers.UvicornWorker", "-w", "2", \
     "-b", "0.0.0.0:8000", "--forwarded-allow-ips", "*", "--timeout", "90"]
