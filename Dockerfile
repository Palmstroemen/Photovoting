# Schlankes Image für die Familien-Diaschau: Python, Pillow (mit HEIC), ffmpeg, Webserver, QR-Codes.
FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/Palmstroemen/Photovoting" \
      org.opencontainers.image.description="Photovoting – Familien-Diaschau zum Mitbewerten" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir aiohttp pillow pillow-heif segno
WORKDIR /app
COPY photovoting /app/photovoting
ENV PYTHONUNBUFFERED=1 PV_DATEN=/daten PV_QUELLEN=/quellen
ENTRYPOINT ["python", "-m", "photovoting"]
CMD ["server"]
