# syntax=docker/dockerfile:1

FROM python:3.12-slim

# Unbuffered logs, no .pyc clutter, and no pip cache baked into the image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HOST=0.0.0.0 \
    PORT=5000 \
    DOWNLOAD_DIR=/downloads \
    ENABLE_LOGGING=false

# ffmpeg: required by yt-dlp for muxing video+audio and MP3 extraction.
# ca-certificates: needed for HTTPS/TLS to the supported sites.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy requirements first so the dependency layer is cached across code changes
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app.py .
COPY templates ./templates
COPY static ./static

# Run as an unprivileged user; /downloads is where temporary media goes
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p "$DOWNLOAD_DIR" \
    && chown -R appuser:appuser /app "$DOWNLOAD_DIR"

USER appuser

EXPOSE 5000
VOLUME ["/downloads"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '5000') + '/healthz', timeout=4)"

# app.py serves via Waitress (WSGI) in production, Flask dev server as fallback
CMD ["python", "app.py"]
