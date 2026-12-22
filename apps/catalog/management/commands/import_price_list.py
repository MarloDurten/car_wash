from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.catalog.price_import import PriceImportError, import_price_list, parse_special_cuts


class Command(BaseCommand):
    help = "Загружает прайс из Excel (.xls): колонки «1 класс» … «5 класс»."

    def add_arguments(self, parser):
        parser.add_argument("file")
        parser.add_argument("--manager", type=Decimal, default=Decimal("10"), help="Доля менеджера, %")
        parser.add_argument("--washer", type=Decimal, default=Decimal("25"), help="Доля мойщика, %")
        parser.add_argument(
            "--special",
            action="append",
            default=[],
            help="Особые доли: «часть названия: менеджер/мойщик». Можно несколько раз.",
        )
        parser.add_argument("--update-cuts", action="store_true", help="Поменять доли и у уже заведённых услуг")

    def handle(self, *args, **options):
        path = Path(options["file"])
        if not path.is_file():
            raise CommandError(f"Файл не найден: {path}")
        try:
            result = import_price_list(
                path.read_bytes(),
                manager_cut=options["manager"],
                washer_cut=options["washer"],
                special=parse_special_cuts("\n".join(options["special"])),
                update_cuts=options["update_cuts"],
            )
        except PriceImportError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            f"Листы: {', '.join(result.sheets)}. Строк прайса: {result.rows}. "
            f"Добавлено услуг: {result.created}, изменено: {result.updated}, без изменений: {result.unchanged}."
        )
