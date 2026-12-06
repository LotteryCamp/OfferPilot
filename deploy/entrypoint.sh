#!/bin/sh
set -eu

OWNER_DSN="${OFFERPILOT_DATABASE_URL:-}"
if [ -z "$OWNER_DSN" ]; then
    echo "必须设置 OFFERPILOT_DATABASE_URL（PostgreSQL 所有者连接串）。" >&2
    exit 1
fi

ORIGIN="${OFFERPILOT_PUBLIC_ORIGIN:-http://localhost:8080}"
ORIGIN="${ORIGIN%/}"
case "$ORIGIN" in
    http://*|https://*) ;;
    *)
        echo "OFFERPILOT_PUBLIC_ORIGIN 必须以 http:// 或 https:// 开头。" >&2
        exit 1
        ;;
esac

case "$ORIGIN" in
    https://*) COOKIE_SECURE=true ;;
    *) COOKIE_SECURE=false ;;
esac

APP_PASSWORD_FILE=/data/app_password
if [ -s "$APP_PASSWORD_FILE" ]; then
    APP_PASSWORD="$(cat "$APP_PASSWORD_FILE")"
else
    APP_PASSWORD="$(/app/.venv/bin/python -c 'import secrets; print(secrets.token_hex(24))')"
    umask 077
    printf '%s' "$APP_PASSWORD" > "$APP_PASSWORD_FILE"
fi
chown offerpilot:offerpilot "$APP_PASSWORD_FILE"
chmod 600 "$APP_PASSWORD_FILE"

echo "等待 PostgreSQL..."
attempt=0
while ! psql "$OWNER_DSN" -tAc 'select 1' >/dev/null 2>&1; do
    attempt=$((attempt + 1))
    if [ "$attempt" -ge 60 ]; then
        echo "连接 PostgreSQL 超时。" >&2
        exit 1
    fi
    sleep 2
done

echo "执行数据库迁移..."
DATABASE_URL="$OWNER_DSN" /app/.venv/bin/python /app/db/migrate.py migrate
DATABASE_URL="$OWNER_DSN" /app/.venv/bin/python /app/db/migrate.py seed

echo "配置应用角色..."
PGCLIENTENCODING=UTF8 psql "$OWNER_DSN" -v ON_ERROR_STOP=1 \
    -v app_password="$APP_PASSWORD" -f /app/db/dev/roles.sql >/dev/null

APP_DSN="$(OWNER_DSN="$OWNER_DSN" APP_PASSWORD="$APP_PASSWORD" /app/.venv/bin/python - <<'PY'
import os
from urllib.parse import quote, urlsplit, urlunsplit

parts = urlsplit(os.environ["OWNER_DSN"])
host = parts.hostname or "localhost"
if ":" in host:
    host = f"[{host}]"
netloc = f"offerpilot_app:{quote(os.environ['APP_PASSWORD'], safe='')}@{host}"
if parts.port:
    netloc += f":{parts.port}"
print(urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment)))
PY
)"

export OFFERPILOT_DATABASE_URL="$APP_DSN"
export OFFERPILOT_HOST=0.0.0.0
export OFFERPILOT_PORT=8000
export OFFERPILOT_ALLOWED_ORIGINS="$ORIGIN"
export OFFERPILOT_COOKIE_SECURE="$COOKIE_SECURE"
export OFFERPILOT_CONFIG_FILE=/data/config.yaml
export OFFERPILOT_MATERIAL_EXPORT_DIR=/data/material_exports
export OFFERPILOT_AVATAR_DIR=/data/avatars
export OFFERPILOT_FACT_DOCUMENT_DIR=/data/fact_documents
export OFFERPILOT_REDIS_URL="${OFFERPILOT_REDIS_URL:-redis://localhost:6379/0}"
export RQ_REDIS_URL="${RQ_REDIS_URL:-$OFFERPILOT_REDIS_URL}"
export FORWARDED_ALLOW_IPS=127.0.0.1

if [ ! -e "$OFFERPILOT_CONFIG_FILE" ]; then
    echo "生成运行配置文件..."
    /app/.venv/bin/python /app/seed_config.py
fi
chown offerpilot:offerpilot "$OFFERPILOT_CONFIG_FILE"
chmod 600 "$OFFERPILOT_CONFIG_FILE"

ADMIN_EMAIL="${OFFERPILOT_ADMIN_EMAIL:-admin@example.com}"
ADMIN_NAME="${OFFERPILOT_ADMIN_NAME:-Admin}"
admin_count="$(psql "$OWNER_DSN" -tAc \
    "select count(*) from core.app_user where account_type = 'admin' and deleted_at is null" \
    | tr -d '[:space:]')"
if [ "$admin_count" = "0" ]; then
    if [ -n "${OFFERPILOT_ADMIN_PASSWORD:-}" ]; then
        ADMIN_PASSWORD="$OFFERPILOT_ADMIN_PASSWORD"
        printf '\n============================================================\n'
        printf 'OfferPilot 首个管理员\n邮箱: %s\n初始密码由 OFFERPILOT_ADMIN_PASSWORD 提供。\n请在首次登录后修改密码。\n' \
            "$ADMIN_EMAIL"
        printf '============================================================\n\n'
    else
        ADMIN_PASSWORD="$(/app/.venv/bin/python -c 'import secrets; print(secrets.token_hex(16))')"
        printf '\n============================================================\n'
        printf 'OfferPilot 首个管理员\n邮箱: %s\n初始密码: %s\n请在首次登录后修改密码。\n' \
            "$ADMIN_EMAIL" "$ADMIN_PASSWORD"
        printf '============================================================\n\n'
    fi
    if ! OFFERPILOT_ADMIN_PASSWORD="$ADMIN_PASSWORD" \
        /app/.venv/bin/offerpilot-admin create --email "$ADMIN_EMAIL" --display-name "$ADMIN_NAME"; then
        echo "管理员创建失败，应用仍会启动；请检查邮箱是否已被占用。" >&2
    fi
fi

echo "启动 OfferPilot..."
exec supervisord -c /app/supervisord.conf