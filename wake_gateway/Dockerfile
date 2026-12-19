FROM python:3.12-alpine

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN addgroup -S appgroup && adduser -S -G appgroup -u 10001 appuser
WORKDIR /app

RUN pip install --no-cache-dir "fastapi>=0.115.0,<1.0.0" "uvicorn>=0.32.0,<1.0.0" "httpx>=0.28.0,<1.0.0"
COPY --chown=10001:appgroup main.py /app/main.py

USER 10001
EXPOSE 8090

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8090"]

