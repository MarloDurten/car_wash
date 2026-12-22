"""Номер версии на экране и вопрос «открыта ли смена» для обновления с GitHub."""

from __future__ import annotations

import io
import sys
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings

from apps.orders.test_full_day import CrmDayTestCase

sys.path.insert(0, str(Path(settings.BASE_DIR) / "installer"))
import crm_tools  # noqa: E402


class VersionTests(CrmDayTestCase):
    def test_version_file_is_read(self):
        expected = (Path(settings.BASE_DIR) / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(settings.APP_VERSION, expected)
        self.assertRegex(expected, r"^\d+\.\d+\.\d+$")

    def test_owner_sees_version_in_settings_and_pages(self):
        self.login("owner")
        self.assertContains(self.client.get("/admin/"), f"Версия программы {settings.APP_VERSION}")
        self.assertContains(self.client.get("/orders/"), f"Версия программы {settings.APP_VERSION}")

    def test_washer_does_not_see_version(self):
        self.login("washer")
        self.assertNotContains(self.client.get("/orders/"), "Версия программы")


class ShiftStatusTests(CrmDayTestCase):
    def status(self):
        out = io.StringIO()
        with redirect_stdout(out):
            crm_tools.cmd_shift_status(SimpleNamespace())
        return out.getvalue().strip()

    def test_closed_then_open(self):
        self.assertEqual(self.status(), "closed")
        self.open_shift()
        self.assertEqual(self.status(), "open")
