#!/usr/bin/env bash
# Update cat-status-bot on this machine from git and rebuild the container.
set -euo pipefail

BRANCH="${BRANCH:-main}"
REMOTE="${REMOTE:-origin}"
HEALTH_URL="http://127.0.0.1:8741/health"
HEALTH_TRIES=30

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

die() {
    echo "Ошибка: $*" >&2
    exit 1
}

need_cmd() {
    command -v "$1" >/dev/null 2>&1 || die "не найдена команда $1"
}

env_value() {
    local key="$1"
    local line
    line="$(grep -E "^${key}=" .env | tail -n 1 || true)"
    printf '%s' "${line#*=}"
}

check_env() {
    local password secret token
    [[ -f .env ]] || die "нет файла .env. Скопируйте .env.example и заполните его."

    token="$(env_value BOT_TOKEN)"
    password="$(env_value ADMIN_PASSWORD)"
    secret="$(env_value SESSION_SECRET)"

    [[ -n "$token" ]] || die "в .env пустой BOT_TOKEN"
    [[ -n "$password" ]] || die "в .env пустой ADMIN_PASSWORD"
    [[ "$password" != "change-me" ]] || die "ADMIN_PASSWORD не должен быть change-me"
    [[ "${#password}" -ge 12 ]] || die "ADMIN_PASSWORD короче 12 символов"
    [[ -n "$secret" ]] || die "в .env пустой SESSION_SECRET"
    [[ "$secret" != "cat-of-the-day-local-session" ]] || die "SESSION_SECRET совпадает со старым значением по умолчанию"
    [[ "${#secret}" -ge 32 ]] || die "SESSION_SECRET короче 32 символов"
}

compose() {
    docker compose "$@"
}

container_running() {
    local id
    id="$(compose ps -q catbot 2>/dev/null || true)"
    [[ -n "$id" ]] && [[ "$(docker inspect -f '{{.State.Running}}' "$id")" == "true" ]]
}

volume_name() {
    local id name
    id="$(compose ps -aq catbot 2>/dev/null || true)"
    if [[ -n "$id" ]]; then
        name="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Name}}{{end}}{{end}}' "$id")"
        if [[ -n "$name" ]]; then
            printf '%s' "$name"
            return
        fi
    fi
    docker volume ls -q | grep -E '(^|_)catbot-data$' | head -n 1
}

backup_volume() {
    local volume stamp dest
    volume="$(volume_name || true)"
    if [[ -z "$volume" ]]; then
        echo "Том с данными ещё не создан, бэкап пропускаю."
        return
    fi

    stamp="$(date -u +%Y%m%d-%H%M%S)"
    dest="$ROOT/data/deploy-backups/$stamp"
    mkdir -p "$dest"

    echo "Снимаю бэкап тома $volume в $dest"
    docker run --rm \
        -v "${volume}:/data:ro" \
        -v "${dest}:/backup" \
        alpine:3.21 \
        tar czf /backup/catbot-data.tgz -C /data .
    echo "Бэкап готов: $dest/catbot-data.tgz"
}

backup_before_update() {
    if container_running && compose exec -T catbot python -c "import app.backup" >/dev/null 2>&1; then
        echo "Делаю штатный бэкап приложения."
        compose exec -T catbot python -m app.backup
        backup_volume
        return
    fi

    if container_running; then
        echo "В текущем контейнере нет app.backup, останавливаю его на время архива тома."
        compose stop catbot
    fi
    backup_volume
}

wait_healthy() {
    local i
    for i in $(seq 1 "$HEALTH_TRIES"); do
        if compose exec -T catbot python -c \
            "import urllib.request; urllib.request.urlopen('${HEALTH_URL}', timeout=3)" \
            >/dev/null 2>&1; then
            echo "Контейнер отвечает на /health."
            return
        fi
        sleep 2
    done
    compose ps || true
    compose logs --tail=80 catbot || true
    die "контейнер не стал healthy"
}

need_cmd git
need_cmd docker
docker compose version >/dev/null 2>&1 || die "нужен Docker Compose"

[[ -d .git ]] || die "запускайте скрипт из клона репозитория"
check_env

if [[ -n "$(git status --porcelain)" ]]; then
    die "в каталоге есть незакоммиченные изменения, сначала разберите их"
fi

echo "Обновляю ${REMOTE}/${BRANCH}"
git fetch "$REMOTE" "$BRANCH"
git checkout "$BRANCH"
git pull --ff-only "$REMOTE" "$BRANCH"

backup_before_update

restart_previous() {
    echo "Сборка не удалась, поднимаю предыдущий контейнер."
    compose start catbot || docker start cat-status-bot-catbot-1 || true
}

echo "Собираю и запускаю новую версию."
echo "При первом запуске этой версии старые коты и их выпадения заменяются колодой из 32 карточек."
if ! compose up -d --build; then
    restart_previous
    die "не удалось собрать или запустить новую версию"
fi
wait_healthy
compose ps
echo "Готово. Админка: http://<адрес-сервера>:8741"
