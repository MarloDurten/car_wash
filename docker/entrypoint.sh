#!/bin/sh
# Car wash CRM (Django) — точка входа контейнера.
# Вызывается из Dockerfile как: sh /app/docker/entrypoint.sh
# Совместим с POSIX sh (не используйте bash-специфику).

set -e

echo "[entrypoint] Car wash CRM — старт"

cd /app

# --- Ожидание PostgreSQL (TCP «жив» не гарантирует готовность auth-схемы) ---
if [ "${SKIP_WAIT_FOR_DB:-0}" != "1" ]; then
  echo "[entrypoint] Ожидание PostgreSQL (${PGHOST:-localhost}:${PGPORT:-5432}, БД ${PGDATABASE:-postgres})..."
  python - <<'PY'
import os, sys, time

import psycopg

host = os.environ.get("PGHOST", "localhost")
port = os.environ.get("PGPORT", "5432")
dbname = os.environ.get("PGDATABASE", "postgres")
user = os.environ.get("PGUSER", "postgres")
password = os.environ.get("PGPASSWORD", "")
timeout = int(os.environ.get("PG_WAIT_TIMEOUT", "90"))
interval = float(os.environ.get("PG_WAIT_INTERVAL", "1"))

conninfo = {
    "host": host,
    "port": port,
    "dbname": dbname,
    "user": user,
    "password": password,
    "connect_timeout": 5,
}

deadline = time.monotonic() + timeout
last_err = None
while time.monotonic() < deadline:
    try:
        with psycopg.connect(**conninfo) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
        print("[entrypoint] PostgreSQL доступен")
        sys.exit(0)
    except Exception as e:
        last_err = e
        time.sleep(interval)

print(f"[entrypoint] Таймаут ожидания БД: {last_err}", file=sys.stderr)
sys.exit(1)
PY
else
  echo "[entrypoint] SKIP_WAIT_FOR_DB=1 — проверка БД пропущена"
fi

# --- Статика (прод или runserver с STATIC_ROOT) ---
if [ "${SKIP_COLLECTSTATIC:-0}" != "1" ]; then
  echo "[entrypoint] collectstatic"
  python manage.py collectstatic --noinput
else
  echo "[entrypoint] SKIP_COLLECTSTATIC=1 — collectstatic пропущен"
fi

# --- Миграции только системных приложений Django ---
if [ "${SKIP_MIGRATE:-0}" != "1" ]; then
  echo "[entrypoint] migrate"
  python manage.py migrate --noinput
else
  echo "[entrypoint] SKIP_MIGRATE=1 — migrate пропущен"
fi

# --- M2M-таблицы для кастомного User (после auth migrate) ---
if [ "${SKIP_ENSURE_AUTH_M2M:-0}" != "1" ]; then
  echo "[entrypoint] ensure_auth_m2m"
  python manage.py ensure_auth_m2m
else
  echo "[entrypoint] SKIP_ENSURE_AUTH_M2M=1 — ensure_auth_m2m пропущен"
fi

# --- CRM-таблицы из docker/upgrade_*.sql (смены, payroll, и т.д.) ---
if [ "${SKIP_CRM_SCHEMA_UPGRADES:-0}" != "1" ]; then
  echo "[entrypoint] apply_crm_schema_upgrades"
  python manage.py apply_crm_schema_upgrades
else
  echo "[entrypoint] SKIP_CRM_SCHEMA_UPGRADES=1 — apply_crm_schema_upgrades пропущен"
fi

# --- Суперпользователь (удобно для docker-compose / первого запуска) ---
if [ "${DJANGO_CREATE_SUPERUSER:-0}" = "1" ]; then
  if [ -z "${DJANGO_ADMIN_USER:-}" ] || [ -z "${DJANGO_ADMIN_PASSWORD:-}" ]; then
    echo "[entrypoint] DJANGO_ADMIN_USER и DJANGO_ADMIN_PASSWORD обязательны при DJANGO_CREATE_SUPERUSER=1" >&2
    exit 1
  fi
  echo "[entrypoint] создание/обновление администратора (${DJANGO_ADMIN_USER})"
  export DJANGO_ADMIN_USER DJANGO_ADMIN_PASSWORD
  python manage.py shell -c "
from django.contrib.auth import get_user_model
import os
User = get_user_model()
username = os.environ['DJANGO_ADMIN_USER']
password = os.environ['DJANGO_ADMIN_PASSWORD']
user, created = User.objects.get_or_create(
    username=username,
    defaults={'email': 'admin@example.com'},
)
if created or not user.has_usable_password():
    user.set_password(password)
user.is_superuser = True
user.is_staff = True
user.save()
print('Админ:', user.username)
"
else
  echo "[entrypoint] DJANGO_CREATE_SUPERUSER!=1 — суперпользователь не трогаем"
fi

echo "[entrypoint] exec:" "$@"
exec "$@"
