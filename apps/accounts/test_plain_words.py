"""Интерфейс говорит понятными словами: жаргон остаётся только в словарике."""

from __future__ import annotations

import re
from decimal import Decimal
from types import SimpleNamespace

from django.test import SimpleTestCase
from django.utils.html import strip_tags

from apps.accounts.glossary import SECTIONS
from apps.accounts.templatetags.ui import money, phone
from apps.audit.labels import TABLES, change_lines, comment_text
from apps.catalog.admin import DiscountForm
from apps.catalog.models import Discount
from apps.orders.test_full_day import CrmDayTestCase
from apps.payments.models import Payment

JARGON = re.compile(
    r"\bCRM\b|Z-отч|\bФОТ\b|P&L|дашборд|маржа|валов|\bпул\b|аудит|ANPR|\bADR\b|\bvs\b"
    r"|\bCSV\b|is_voided|paid_at|Record ID|INSERT|UPDATE|DISCOUNT_REASON|ГРЗ|снимок"
    r"|\bowner\b|\bmanager\b|\bwasher\b|orders\b|work_shifts|Django",
    re.IGNORECASE,
)


class PlainWordsTests(CrmDayTestCase):
    def visible_text(self, url):
        html = self.client.get(url, follow=True).content.decode()
        html = re.sub(r"<(script|style)\b.*?</\1>", "", html, flags=re.S)
        # Логины тестовых сотрудников совпадают с кодами ролей.
        text = strip_tags(html)
        for name in ("manager2", "washer2", "manager", "washer", "owner"):
            text = text.replace(name, "")
        return text

    def test_no_jargon_on_pages(self):
        shift = self.open_shift()
        order = self.new_order(discount=self.discount.pk)
        self.make_ready(order)
        ready = self.new_order(plate="В777ОР99")
        self.make_ready(ready)
        self.pay(order, "900.00")
        self.login("owner")
        pages = [
            "/dashboard/", "/orders/", "/orders/new/", f"/orders/{order.pk}/", f"/orders/{ready.pk}/",
            f"/orders/{ready.pk}/edit/", f"/shifts/{shift.pk}/", f"/shifts/{shift.pk}/z-report/",
            "/shifts/close/", "/shifts/history/", "/reports/", "/reports/margin/", "/reports/pl/",
            "/payroll/", "/payroll/new/", "/payroll/reconciliation/", "/audit/history/",
            f"/audit/orders/{order.pk}/", "/orders/my-earnings-manager/", "/admin/",
            "/admin/accounts/user/add/", "/admin/catalog/discount/add/", "/net-takoy-stranicy/",
        ]
        for url in pages:
            with self.subTest(url=url):
                self.assertEqual(JARGON.findall(self.visible_text(url)), [])

    def test_glossary_explains_old_words(self):
        page = self.visible_text("/help/words/")
        for word in ("Z-отчёт", "ФОТ", "P&amp;L", "Маржа", "Дашборд", "ANPR"):
            self.assertIn(word, page)

    def test_glossary_links_lead_to_terms(self):
        slugs = [t.slug for _, terms in SECTIONS for t in terms]
        self.assertEqual(len(slugs), len(set(slugs)))
        for needed in ("summary", "income", "cashflow"):
            self.assertIn(needed, slugs)

    def test_every_audited_table_has_a_name(self):
        from apps.audit.models import AuditLog

        order = self.open_shift() and self.new_order()
        self.make_ready(order)
        self.pay(order)
        names = set(AuditLog.objects.order_by().values_list("table_name", flat=True))
        self.assertLessEqual(names, set(TABLES))
        self.assertTrue(Payment.objects.exists())


class WordingHelpersTests(SimpleTestCase):
    def test_money(self):
        self.assertEqual(money(Decimal("12000.00")), "12\u00a0000\u00a0₽")
        self.assertEqual(money(Decimal("-50.5")), "−50,50\u00a0₽")
        self.assertEqual(money(0), "0\u00a0₽")
        self.assertEqual(money(None), "—")

    def test_phone(self):
        self.assertEqual(phone("79161234567"), "+7\u00a0916\u00a0123-45-67")
        self.assertEqual(phone(""), "—")

    def test_change_lines_show_only_real_changes(self):
        entry = SimpleNamespace(
            table_name="orders",
            action="UPDATE",
            old_values={"status": "pending", "comment": "", "box_id": 1},
            new_values={"status": "in_progress", "comment": "", "box_id": 1},
        )
        self.assertEqual(change_lines(entry), ["Статус: Ожидает → В работе"])

    def test_names_replace_numbers(self):
        entry = SimpleNamespace(
            table_name="order_washers", action="INSERT", old_values=None,
            new_values={"order_id": 1, "washer_id": 7},
        )
        self.assertEqual(change_lines(entry, {"washer_id": {7: "ivan"}}), ["Мойщик: ivan"])

    def test_service_comments_are_hidden_or_translated(self):
        self.assertEqual(comment_text("Автоматический аудит: создание записи"), "")
        self.assertEqual(comment_text("DISCOUNT_REASON: друг"), "Причина скидки: друг")

    def test_old_discount_type_keeps_its_meaning(self):
        form = DiscountForm(instance=Discount(type_of_discount="owner_approval"))
        self.assertEqual(form.initial["type_of_discount"], "requires_reason")
