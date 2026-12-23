FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV WEB_HOST=0.0.0.0
ENV WEB_PORT=8741
ENV DATABASE_PATH=/data/catbot.db
ENV UPLOAD_DIR=/data/uploads
ENV BACKUP_DIR=/data/backups

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY scripts ./scripts

RUN python scripts/make_seed_images.py

EXPOSE 8741

CMD ["python", "-m", "app.main"]
