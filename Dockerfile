FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV WEB_HOST=0.0.0.0
ENV WEB_PORT=8741
ENV DATABASE_PATH=/data/catbot.db
ENV UPLOAD_DIR=/data/uploads

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin appuser \
    && mkdir -p /data && chown -R appuser:appuser /data /app

COPY requirements-prod.txt .
RUN pip install --no-cache-dir -r requirements-prod.txt

COPY app ./app
COPY scripts ./scripts

RUN python scripts/make_seed_images.py && chown -R appuser:appuser /app

USER appuser

EXPOSE 8741

CMD ["python", "-m", "app.main"]