FROM python:3.13-alpine
WORKDIR /srv
COPY app /srv/app
ENV CONFIG_DIR=/config PORT=7421 PYTHONUNBUFFERED=1
EXPOSE 7421
VOLUME /config
# Starts as root only to give /config to PUID:PGID, then drops to that user (see app/main.py).
CMD ["python", "-m", "app"]
