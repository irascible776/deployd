FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    APP_VERSION=v1

# Run as a non-root user to match GhostShip's workload security defaults.
RUN addgroup -S appgroup && adduser -S -G appgroup -u 10001 appuser

WORKDIR /app
COPY --chown=10001:appgroup app.py /app/app.py

USER 10001
EXPOSE 8000

CMD ["python3", "/app/app.py"]

