#!/usr/bin/env bash
# Deploy the current main branch to a remote server over SSH.
set -euo pipefail

usage() {
    cat <<'EOF'
Использование:
  scripts/deploy-remote.sh user@server /path/to/cat-status-bot

Переменные:
  BRANCH   ветка для выкладки, по умолчанию main
  REMOTE   git remote на сервере, по умолчанию origin
EOF
}

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || $# -lt 2 ]]; then
    usage
    exit 1
fi

HOST="$1"
APP_DIR="$2"
BRANCH="${BRANCH:-main}"
REMOTE="${REMOTE:-origin}"

ssh -o BatchMode=yes "$HOST" "test -d $(printf '%q' "$APP_DIR")/.git" \
    || {
        echo "Ошибка: на $HOST нет git-клона в $APP_DIR" >&2
        exit 1
    }

# Сначала подтянуть ветку: на старой версии scripts/deploy.sh ещё может не быть.
ssh "$HOST" "cd $(printf '%q' "$APP_DIR") && git fetch $(printf '%q' "$REMOTE") $(printf '%q' "$BRANCH") && git checkout $(printf '%q' "$BRANCH") && git pull --ff-only $(printf '%q' "$REMOTE") $(printf '%q' "$BRANCH") && BRANCH=$(printf '%q' "$BRANCH") REMOTE=$(printf '%q' "$REMOTE") bash scripts/deploy.sh"
