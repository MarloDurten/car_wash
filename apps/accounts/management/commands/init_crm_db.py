"""
Полная подготовка базы одной командой: схема CRM, миграции Django, обновления.
Безопасно повторять: существующие данные не меняются.
"""

from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import connection, transaction


def apply_init_sql() -> bool:
    """Создаёт таблицы CRM из docker/init, если базы ещё нет. True — если создала."""
    if "users" in connection.introspection.table_names():
        return False
    with transaction.atomic(), connection.cursor() as cursor:
        for path in sorted((Path(settings.BASE_DIR) / "docker" / "init").glob("*.sql")):
            cursor.execute(path.read_text(encoding="utf-8"))
    return True


class Command(BaseCommand):
    help = "Создаёт или обновляет схему базы CRM."

    def handle(self, *args, **options):
        created = apply_init_sql()
        self.stdout.write("Схема CRM создана." if created else "Схема CRM уже есть.")
        call_command("migrate", interactive=False, verbosity=0)
        call_command("ensure_auth_m2m")
        call_command("apply_crm_schema_upgrades")
