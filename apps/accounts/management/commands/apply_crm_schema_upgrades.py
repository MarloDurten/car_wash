"""
Идемпотентные SQL-обновления CRM-схемы для БД, созданных до новых init/upgrade-скриптов.
"""

from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, connections


UPGRADE_FILES = (
    "upgrade_financial_fixes.sql",
    "upgrade_financial_integrity.sql",
    "upgrade_employee_payroll.sql",
    "upgrade_work_shifts.sql",
    "upgrade_anpr_pipeline.sql",
    "upgrade_price_list.sql",
)


class Command(BaseCommand):
    help = "Применяет docker/upgrade_*.sql к существующей PostgreSQL БД."

    def handle(self, *args, **options):
        if connection.vendor != "postgresql":
            self.stderr.write(self.style.WARNING("Только PostgreSQL; пропуск."))
            return

        docker_dir = Path(settings.BASE_DIR) / "docker"
        for name in UPGRADE_FILES:
            path = docker_dir / name
            if not path.is_file():
                self.stderr.write(self.style.WARNING(f"Пропуск (нет файла): {path}"))
                continue
            sql = path.read_text(encoding="utf-8")
            with connection.cursor() as cursor:
                cursor.execute(sql)
            self.stdout.write(self.style.SUCCESS(f"Применено: {name}"))

        photo_alias = "photo_meta"
        if photo_alias in settings.DATABASES:
            path = docker_dir / "upgrade_anpr_pipeline.sql"
            if path.is_file():
                sql = path.read_text(encoding="utf-8")
                with connections[photo_alias].cursor() as cursor:
                    cursor.execute(sql)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Применено в {photo_alias}: upgrade_anpr_pipeline.sql"
                    )
                )

        self.stdout.write(self.style.SUCCESS("CRM schema upgrades завершены."))
