FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    WEB_HOST=0.0.0.0 \
    WEB_PORT=8741 \
    DATABASE_PATH=/data/catbot.db \
    UPLOAD_DIR=/data/uploads \
    BACKUP_DIR=/data/backups \
    BACKUP_KEEP=14

COPY pyproject.toml README.md ./

RUN python -c 'import pathlib, tomllib; deps = tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]["dependencies"]; pathlib.Path("/tmp/requirements.txt").write_text("\n".join(deps) + "\n")' \
    && pip install --no-cache-dir -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt

COPY app ./app
COPY scripts ./scripts

RUN PYTHONPATH=/app python scripts/make_seed_images.py \
    && useradd --create-home --uid 10001 catbot \
    && mkdir -p /data/uploads /data/backups \
    && chown -R catbot:catbot /app /data

USER catbot

EXPOSE 8741

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8741/health', timeout=3)"

CMD ["python", "-m", "app.main"]
