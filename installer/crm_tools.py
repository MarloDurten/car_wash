"""
Служебные действия CRM на рабочем компьютере. Вызывается установщиком и задачами Windows.

  python installer/crm_tools.py env --port 8000 --pg-port 5433 --media ... --pg-bin ... --backups ...
  python installer/crm_tools.py database      (пароль суперпользователя PostgreSQL в CRM_PG_SUPERPASS)
  python installer/crm_tools.py owner
  python installer/crm_tools.py serve --log ...
  python installer/crm_tools.py backup
  python installer/crm_tools.py restore ФАЙЛ.dump
  python installer/crm_tools.py shift-status  (печатает open, если смена открыта, иначе closed)
"""

from __future__ import annotations

import argparse
import getpass
import os
import secrets
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = APP_DIR / ".env"
KEEP_BACKUPS = 30


def load_env() -> None:
    from dotenv import load_dotenv

    load_dotenv(ENV_FILE)


def setup_django() -> None:
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    sys.path.insert(0, str(APP_DIR))
    import django

    django.setup()


def cmd_env(args) -> None:
    """Создаёт .env с новыми паролями. Существующий файл не трогает."""
    if ENV_FILE.exists():
        print(".env уже есть, оставляю как есть.")
        return
    values = {
        "DJANGO_SECRET_KEY": secrets.token_urlsafe(50),
        "DJANGO_DEBUG": "false",
        "DJANGO_ALLOWED_HOSTS": "localhost,127.0.0.1",
        "CRM_SITE_NAME": "Автомойка",
        "CRM_ALLOW_LAN": "true",
        "CRM_PORT": args.port,
        "CRM_MEDIA_ROOT": Path(args.media).as_posix(),
        "CRM_PG_BIN": Path(args.pg_bin).as_posix(),
        "CRM_BACKUP_DIR": Path(args.backups).as_posix(),
        # Точка работает по http внутри локальной сети.
        "DJANGO_SESSION_COOKIE_SECURE": "false",
        "DJANGO_CSRF_COOKIE_SECURE": "false",
        "PGDATABASE": "carwash_crm",
        "PGUSER": "crm",
        "PGPASSWORD": secrets.token_hex(24),
        "PGHOST": "127.0.0.1",
        "PGPORT": args.pg_port,
        "SHIFT_GATE_MODE": "strict",
        "SHIFT_CASH_VARIANCE_COMMENT_THRESHOLD": "1.00",
        "ANPR_ENABLED": "false",
        "ORDER_PHOTO_STORAGE_BACKEND": "local",
        "EMAIL_ENABLED": "false",
        "EMAIL_HOST": "",
        "EMAIL_PORT": "465",
        "EMAIL_USE_SSL": "true",
        "EMAIL_HOST_USER": "",
        "EMAIL_HOST_PASSWORD": "",
        "EMAIL_FROM": "",
        "SHIFT_REPORT_RECIPIENTS": "",
    }
    body = "".join(f"{key}={value}\n" for key, value in values.items())
    ENV_FILE.write_text(body, encoding="utf-8")
    print("Создан .env с новыми паролями.")


def cmd_database(args) -> None:
    """Пользователь и база PostgreSQL, таблицы CRM, статика."""
    load_env()
    import psycopg
    from psycopg import sql

    name, user, password = (os.environ[k] for k in ("PGDATABASE", "PGUSER", "PGPASSWORD"))
    with psycopg.connect(
        host=os.environ["PGHOST"], port=os.environ["PGPORT"], dbname="postgres",
        user="postgres", password=os.environ["CRM_PG_SUPERPASS"], autocommit=True,
    ) as conn:
        exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [user]).fetchone()
        action = "ALTER" if exists else "CREATE"
        conn.execute(
            sql.SQL(action + " ROLE {} LOGIN PASSWORD {}").format(
                sql.Identifier(user), sql.Literal(password)
            )
        )
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [name]).fetchone():
            conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {} ENCODING 'UTF8' TEMPLATE template0").format(
                    sql.Identifier(name), sql.Identifier(user)
                )
            )
    setup_django()
    from django.core.management import call_command

    call_command("init_crm_db")
    call_command("collectstatic", interactive=False, verbosity=0)
    from django.db import connection

    with connection.cursor() as cursor:
        cursor.execute("SELECT upper('ж') = 'Ж'")
        if not cursor.fetchone()[0]:
            print("ВНИМАНИЕ: база не знает русских букв, поиск будет зависеть от регистра.")
    print("База готова.")


def cmd_owner(args) -> None:
    """Первый пользователь — владелец. Если владелец уже есть, ничего не делает."""
    setup_django()
    from django.contrib.auth import get_user_model
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    from apps.accounts.models import Role

    User = get_user_model()
    if User.objects.filter(is_superuser=True, is_active=True).exists():
        print("Владелец уже создан, пропускаю.")
        return
    print("\nСоздаём учётную запись владельца.")
    username = input("Логин (Enter — owner): ").strip() or "owner"
    user = User(username=username, is_staff=True, is_superuser=True)
    while True:
        password = getpass.getpass("Пароль (не короче 8 символов, на экране не виден): ")
        try:
            validate_password(password, user)
        except ValidationError as exc:
            print("  " + " ".join(exc.messages))
            continue
        if password == getpass.getpass("Повторите пароль: "):
            break
        print("  Пароли не совпали.")
    user.role = Role.objects.get(name="owner")
    user.set_password(password)
    user.save()
    print(f"Владелец {username} создан.")


def cmd_serve(args) -> None:
    load_env()
    if args.log:
        Path(args.log).parent.mkdir(parents=True, exist_ok=True)
        os.environ["CRM_LOG_FILE"] = args.log
    setup_django()
    import logging

    from django.db import OperationalError, connection
    from waitress import serve

    from config.wsgi import application

    log = logging.getLogger("crm.serve")
    # После включения компьютера PostgreSQL может стартовать позже CRM.
    deadline = time.monotonic() + 180
    while True:
        try:
            connection.ensure_connection()
            connection.close()
            break
        except OperationalError as exc:
            if time.monotonic() > deadline:
                log.error("PostgreSQL недоступен: %s", exc)
                raise SystemExit(1) from exc
            time.sleep(2)
    port = int(os.environ.get("CRM_PORT", "8000"))
    log.info("CRM запущена на порту %s", port)
    serve(application, host="0.0.0.0", port=port, threads=8, ident=None)


def _pg_tool(name: str) -> str:
    folder = os.environ.get("CRM_PG_BIN", "")
    return str(Path(folder) / name) if folder else name


def _connection_args() -> list[str]:
    return [
        "--host", os.environ["PGHOST"], "--port", os.environ["PGPORT"],
        "--username", os.environ["PGUSER"], "--no-password",
    ]


def cmd_backup(args) -> Path:
    load_env()
    folder = Path(os.environ.get("CRM_BACKUP_DIR") or APP_DIR / "backups")
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"crm_{datetime.now():%Y-%m-%d_%H%M%S}.dump"
    partial = target.with_suffix(".part")
    subprocess.run(
        [_pg_tool("pg_dump"), *_connection_args(), "--format=custom", "--file", str(partial),
         os.environ["PGDATABASE"]],
        check=True,
    )
    # Копия, которую нельзя прочитать, — не копия.
    subprocess.run(
        [_pg_tool("pg_restore"), "--list", str(partial)], check=True, stdout=subprocess.DEVNULL
    )
    partial.rename(target)
    for old in sorted(folder.glob("crm_*.dump"))[:-KEEP_BACKUPS]:
        old.unlink()
    print(f"Копия сохранена: {target}")
    return target


def cmd_restore(args) -> None:
    source = Path(args.file).resolve()
    if not source.is_file():
        raise SystemExit(f"Файл не найден: {source}")
    print("Текущие данные будут заменены данными из копии:", source.name)
    if input("Напишите ДА, чтобы продолжить: ").strip().upper() != "ДА":
        raise SystemExit("Отменено.")
    print("Сначала сохраняю текущее состояние.")
    cmd_backup(args)
    subprocess.run(
        [_pg_tool("pg_restore"), *_connection_args(), "--dbname", os.environ["PGDATABASE"],
         "--clean", "--if-exists", "--no-owner", "--single-transaction", str(source)],
        check=True,
    )
    setup_django()
    from django.core.management import call_command

    call_command("init_crm_db")
    print("Восстановлено.")


def cmd_shift_status(args) -> None:
    """Для обновления: открыта ли сейчас смена."""
    load_env()
    setup_django()
    from apps.shifts.models import WorkShift

    print("open" if WorkShift.objects.filter(status=WorkShift.Status.OPEN).exists() else "closed")


def main() -> None:
    parser = argparse.ArgumentParser(description="Служебные действия CRM")
    sub = parser.add_subparsers(dest="command", required=True)
    env = sub.add_parser("env")
    for name in ("port", "pg-port", "media", "pg-bin", "backups"):
        env.add_argument(f"--{name}", required=True)
    sub.add_parser("database")
    sub.add_parser("owner")
    serve = sub.add_parser("serve")
    serve.add_argument("--log", default="")
    sub.add_parser("backup")
    sub.add_parser("restore").add_argument("file")
    sub.add_parser("shift-status")
    args = parser.parse_args()
    # psycopg и утилиты PostgreSQL читают пароль из окружения.
    globals()[f"cmd_{args.command.replace('-', '_')}"](args)


if __name__ == "__main__":
    main()
