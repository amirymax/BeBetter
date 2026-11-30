#!/usr/bin/env bash
# Deploy BeBetter on the server. Installed as /usr/local/bin/bebetter-deploy (root-owned),
# run as the "bebetter" user:  bebetter-deploy backend|frontend|all
# GitHub Actions calls it over SSH with a key that is locked to this command.
set -euo pipefail

ROOT=/srv/bebetter
TARGET="${1:-${SSH_ORIGINAL_COMMAND:-}}"

if [[ "$(id -un)" != "bebetter" ]]; then
    echo "Run as the bebetter user (sudo -u bebetter bebetter-deploy ...)" >&2
    exit 1
fi

exec 9>"$ROOT/.deploy.lock"
flock 9   # one deploy at a time

log() { echo "[$(date -u +%H:%M:%S)] $*"; }

update_repo() {
    git -C "$1" fetch --quiet origin main
    git -C "$1" reset --quiet --hard origin/main
    log "$(basename "$1") at $(git -C "$1" log -1 --format='%h %s')"
}

wait_healthy() {  # url
    for _ in $(seq 1 30); do
        if curl -fsS -o /dev/null "$1"; then log "healthy: $1"; return 0; fi
        sleep 1
    done
    log "NOT healthy: $1"; return 1
}

deploy_backend() {
    local dir="$ROOT/backend"
    update_repo "$dir"
    [[ -x "$dir/.venv/bin/python" ]] || python3 -m venv "$dir/.venv"
    "$dir/.venv/bin/pip" install --quiet --upgrade pip
    "$dir/.venv/bin/pip" install --quiet -r "$dir/requirements.txt"
    (cd "$dir" && .venv/bin/python manage.py migrate --noinput && .venv/bin/python manage.py collectstatic --noinput --verbosity 0)
    if grep -q '^TELEGRAM_BOT_TOKEN=.' "$dir/.env"; then
        (cd "$dir" && .venv/bin/python manage.py telegram_webhook) || log "WARNING: could not set Telegram webhook"
    fi
    sudo /usr/bin/systemctl restart bebetter-api.service
    wait_healthy_status 8100
}

wait_healthy_status() {  # API returns 401 when up; accept any HTTP answer
    for _ in $(seq 1 30); do
        code=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1/api/auth/me/" || true)
        if [[ "$code" =~ ^[2-4][0-9][0-9]$ ]]; then log "backend answering ($code)"; return 0; fi
        sleep 1
    done
    log "backend NOT answering"; return 1
}

deploy_frontend() {
    local dir="$ROOT/frontend"
    update_repo "$dir"
    (
        cd "$dir"
        bun install --frozen-lockfile
        rm -rf .output
        NITRO_PRESET=node-server VITE_USE_MOCKS=false VITE_API_URL=https://bebetter.site bun run build
    )
    # Swap the new build in only after it built successfully.
    rm -rf "$ROOT/web.new"
    cp -a "$dir/.output" "$ROOT/web.new"
    [[ -d "$ROOT/web" ]] && mv "$ROOT/web" "$ROOT/web.old"
    mv "$ROOT/web.new" "$ROOT/web"
    sudo /usr/bin/systemctl restart bebetter-web.service
    if wait_healthy http://127.0.0.1:3100/; then
        rm -rf "$ROOT/web.old"
    elif [[ -d "$ROOT/web.old" ]]; then
        log "rolling back frontend"
        rm -rf "$ROOT/web" && mv "$ROOT/web.old" "$ROOT/web"
        sudo /usr/bin/systemctl restart bebetter-web.service
        exit 1
    fi
}

case "$TARGET" in
    backend)  deploy_backend ;;
    frontend) deploy_frontend ;;
    all)      deploy_backend; deploy_frontend ;;
    *) echo "usage: bebetter-deploy backend|frontend|all" >&2; exit 2 ;;
esac
log "deploy $TARGET done"
