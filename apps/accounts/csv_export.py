"""CSV, который русский Excel открывает двойным щелчком: BOM, «;» и десятичная запятая."""

from __future__ import annotations

import csv
from decimal import Decimal

from django.http import HttpResponse


def _cell(value):
    if isinstance(value, Decimal):
        return str(value).replace(".", ",")
    if isinstance(value, str) and len(value) > 1 and value[0] in "=+-@":
        # Иначе Excel выполнит название услуги или логин как формулу.
        return "'" + value
    return "" if value is None else value


class CsvExport:
    def __init__(self, filename: str):
        self.response = HttpResponse(content_type="text/csv; charset=utf-8")
        self.response["Content-Disposition"] = f'attachment; filename="{filename}"'
        self.response.write("\ufeff")
        self._writer = csv.writer(self.response, delimiter=";")

    def writerow(self, row) -> None:
        self._writer.writerow([_cell(v) for v in row])
