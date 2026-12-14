FROM python:3.13-alpine
LABEL org.opencontainers.image.source="https://github.com/flesheatingbug/mcd" \
      org.opencontainers.image.title="mcd-relay" \
      org.opencontainers.image.description="Mirror Clone Desktop relay: dashboard and tunnel to mcd hosts"
WORKDIR /srv
COPY app /srv/app
ENV CONFIG_DIR=/config PORT=7421 PYTHONUNBUFFERED=1
EXPOSE 7421
VOLUME /config
# Starts as root only to give /config to PUID:PGID, then drops to that user (see app/main.py).
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:7421/health')"
CMD ["python", "-m", "app"]
