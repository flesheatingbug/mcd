FROM python:3.13-alpine
WORKDIR /app
COPY relay.py /app/relay.py
ENV CONFIG_DIR=/config PORT=7421 PYTHONUNBUFFERED=1
EXPOSE 7421
VOLUME /config
USER 1000:1000
CMD ["python", "/app/relay.py"]
