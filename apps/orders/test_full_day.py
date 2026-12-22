"""Рабочий день точки целиком: страницы CRM + настоящая PostgreSQL, без заглушек."""

from __future__ import annotations

import tempfile
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.test import TestCase, override_settings

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.catalog.models import Box, Discount, Service
from apps.orders.models import Order
from apps.payments.models import Payment
from apps.payroll.models import EmployeePayout
from apps.shifts.models import WorkShift

PASSWORD = "test-pass-123"


class CrmDayTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.users = {}
        for name, role in [
            ("owner", "owner"),
            ("manager", "manager"),
            ("manager2", "manager"),
            ("washer", "washer"),
            ("washer2", "washer"),
        ]:
            user = get_user_model()(username=name, role=Role.objects.get(name=role))
            user.set_password(PASSWORD)
            if name == "owner":
                user.is_staff = user.is_superuser = True
            user.save()
            cls.users[name] = user
        cls.box = Box.objects.create(name="Пост 1")
        cls.service = Service.objects.create(
            name="Комплекс", type_of_service="wash", price=1000, manager_cut=5, washer_cut=30
        )
        cls.discount = Discount.objects.create(name_of_discount="Акция", percentage=10)

    def setUp(self):
        self.login("manager")

    def login(self, name):
        self.client.logout()
        self.assertTrue(self.client.login(username=name, password=PASSWORD))

    def post(self, url, data=None, expect=""):
        response = self.client.post(url, data or {}, follow=True)
        self.assertEqual(response.status_code, 200, url)
        if expect:
            self.assertContains(response, expect)
        return response

    def open_shift(self, washers=("washer",)):
        self.post(
            "/shifts/open/",
            {"manager_present": "on", "washers": [self.users[w].pk for w in washers]},
        )
        return WorkShift.objects.get(status="open")

    def new_order(self, plate="А123ВС77", **extra):
        self.post(
            "/orders/new/",
            {
                "client_mode": "new",
                "new_client_name": "Иван",
                "phone_entry_mode": "phone_ru",
                "new_client_phone": "8 900 123-45-67",
                "plate_entry_mode": "plate_ru",
                "new_car_plate": plate,
                "box": self.box.pk,
                "services": [self.service.pk],
                "washers": [self.users["washer"].pk],
                **extra,
            },
        )
        return Order.objects.latest("pk")

    def make_ready(self, order):
        for status in ("in_progress", "ready_for_payment"):
            self.post(f"/orders/{order.pk}/transition/", {"status_to": status})

    def pay(self, order, amount="1000.00", payment_type="cash", expect="заказ закрыт"):
        self.post(
            f"/orders/{order.pk}/close/", {"amount": amount, "payment_type": payment_type}, expect
        )


@override_settings(SHIFT_GATE_MODE="strict", EMAIL_ENABLED=False)
class FullDayTests(CrmDayTestCase):
    def test_day_from_open_to_z_report(self):
        shift = self.open_shift()
        self.post(
            f"/shifts/{shift.pk}/cash-operations/",
            {"operation_type": "opening", "amount": "3000", "comment": "размен"},
            "Операция с кассой записана",
        )
        order = self.new_order(discount=self.discount.pk)

        self.login("washer")
        self.make_ready(order)
        order.refresh_from_db()
        self.assertEqual(order.status, "ready_for_payment")

        self.login("manager")
        self.pay(order, "1000.00", expect="должна совпадать")
        self.pay(order, "900.00")
        second = self.new_order(plate="В777ОР99")
        self.make_ready(second)
        self.pay(second, "1000.00", "card")

        # ФОТ считается от суммы без скидки.
        order.refresh_from_db()
        self.assertEqual(order.washer_pool_at_close, Decimal("300.00"))

        self.post("/shifts/close/", {"actual_cash": "3850"}, "Касса не сошлась")
        self.post("/shifts/close/", {"actual_cash": "3850", "comment": "недостача"}, "закрыта")
        shift.refresh_from_db()
        self.assertEqual(shift.expected_revenue, Decimal("1900.00"))
        self.assertEqual(shift.expected_cash, Decimal("3900.00"))
        self.assertEqual(shift.variance, Decimal("-50.00"))
        self.assertContains(self.client.get(f"/shifts/{shift.pk}/z-report/"), "размен")
        csv_body = self.client.get(f"/shifts/{shift.pk}/z-report.csv").content.decode("utf-8")
        self.assertTrue(csv_body.startswith("﻿"))
        self.assertIn("Расхождение;-50,00", csv_body)

    def test_every_page_opens_for_its_role(self):
        shift = self.open_shift()
        order = self.new_order()
        manager = [
            "/dashboard/", "/reports/", "/reports/?by_shift=1", "/reports/export.csv",
            "/payroll/new/", "/orders/", "/orders/new/",
            f"/orders/{order.pk}/", f"/orders/{order.pk}/edit/", "/orders/my-earnings-manager/",
            f"/shifts/{shift.pk}/", "/shifts/close/", f"/shifts/{shift.pk}/z-report/",
        ]
        owner = [
            *manager, "/payroll/", "/payroll/reconciliation/", "/shifts/history/", "/reports/margin/", "/reports/pl/",
            "/audit/history/", "/help/words/", f"/audit/orders/{order.pk}/", "/admin/",
            "/admin/accounts/user/", "/admin/accounts/user/add/", "/admin/catalog/service/add/",
            "/admin/clients/client/", f"/admin/orders/order/{order.pk}/change/",
            "/admin/payroll/employeepayout/", "/admin/payments/payment/",
            f"/admin/shifts/workshift/{shift.pk}/change/",
        ]
        for name, urls in {
            "manager": manager,
            "owner": owner,
            "washer": ["/orders/", f"/orders/{order.pk}/", "/orders/my-earnings/", "/help/words/"],
        }.items():
            self.login(name)
            for url in urls:
                with self.subTest(user=name, url=url):
                    self.assertEqual(self.client.get(url).status_code, 200)

    def test_washer_has_no_access_to_money_and_other_orders(self):
        shift = self.open_shift(washers=("washer", "washer2"))
        order = self.new_order()
        self.login("washer2")
        self.assertEqual(self.client.get(f"/orders/{order.pk}/").status_code, 404)
        for url in ("/orders/new/", "/shifts/close/", f"/shifts/{shift.pk}/", "/payroll/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(f"/orders/{order.pk}/close/").status_code, 403)

    def test_cancelled_order_is_final(self):
        self.open_shift()
        order = self.new_order()
        self.post(f"/orders/{order.pk}/cancel/", {"reason": "клиент уехал"}, "Заказ отменён")
        order.refresh_from_db()
        self.assertEqual(order.status, "cancelled")
        self.post(f"/orders/{order.pk}/edit/", expect="нельзя редактировать")

    def test_owner_refunds_order_once(self):
        shift = self.open_shift()
        order = self.new_order()
        self.make_ready(order)
        self.pay(order)
        self.login("owner")
        self.post(f"/orders/{order.pk}/refund/", {"reason": "претензия"}, "Возврат денег записан")
        self.post(f"/orders/{order.pk}/refund/", {"reason": "ещё раз"}, "только для закрытого")
        self.assertEqual(
            sorted(Payment.objects.values_list("amount", flat=True)),
            [Decimal("-1000.00"), Decimal("1000.00")],
        )
        self.assertContains(self.client.get(f"/shifts/{shift.pk}/z-report/"), "0\u00a0₽")

    def test_reopen_and_pay_again(self):
        self.open_shift()
        order = self.new_order()
        self.make_ready(order)
        self.pay(order, payment_type="card")
        self.login("owner")
        self.post(f"/orders/{order.pk}/reopen/", {"reason": "не тот способ"}, "Примите её заново")
        self.login("manager")
        self.pay(order, payment_type="cash")
        self.assertEqual(Payment.for_revenue().get().payment_type, "cash")

    def test_unfinished_orders_move_to_next_shift_and_can_be_paid(self):
        self.open_shift()
        order = self.new_order()
        self.make_ready(order)
        self.post("/shifts/close/", {"actual_cash": "0"}, "Незавершённых заказов: 1")
        self.post("/shifts/close/", {"actual_cash": "0", "comment": "заберут утром"})
        new_shift = self.open_shift()
        order.refresh_from_db()
        self.assertEqual(order.shift_id, new_shift.pk)
        self.assertTrue(AuditLog.objects.filter(comment__contains="перенесён").exists())
        self.pay(order)

    def test_second_manager_and_late_washer_join_open_shift(self):
        shift = self.open_shift()
        self.login("manager2")
        self.post(
            "/orders/new/",
            {
                "client_mode": "new", "new_client_name": "П", "phone_entry_mode": "phone_ru",
                "plate_entry_mode": "plate_ru", "new_car_plate": "А001АА77",
                "services": [self.service.pk],
            },
            "Вы не в составе открытой смены",
        )
        for name in ("manager2", "washer2"):
            self.post(
                f"/shifts/{shift.pk}/attendance/", {"employee": self.users[name].pk}, "в смену"
            )
        self.assertEqual(self.new_order().manager, self.users["manager2"])

    def test_edit_order_keeps_payment_rules(self):
        self.open_shift()
        order = self.new_order()
        page = self.client.get(f"/orders/{order.pk}/edit/")
        self.post(
            f"/orders/{order.pk}/edit/",
            {
                "client": order.client_id, "car": order.car_id, "box": self.box.pk,
                "discount": self.discount.pk, "services": [self.service.pk],
                "washers": [self.users["washer"].pk], "comment": "",
                "updated_at": str(page.context["form"]["updated_at"].value()),
            },
            "Заказ сохранён",
        )

    def test_payout_paid_once_and_voidable(self):
        self.open_shift()
        order = self.new_order()
        self.make_ready(order)
        self.pay(order)
        day = str(order.created_at.date())
        self.login("owner")
        data = {
            "employee": self.users["washer"].pk, "payout_type": "payroll", "amount": "300",
            "accrual_period_start": day, "accrual_period_end": day, "build_accrual_lines": "on",
        }
        self.post("/payroll/new/", data, "Выплата записана")
        self.post("/payroll/new/", data, "или они уже оплачены")
        payout = EmployeePayout.objects.get()
        url = f"/admin/payroll/employeepayout/{payout.pk}/change/"
        self.client.post(url, {"is_voided": "on", "comment": "ошибка",
            "accrual_lines-TOTAL_FORMS": "0", "accrual_lines-INITIAL_FORMS": "0"})
        payout.refresh_from_db()
        self.assertTrue(payout.is_voided)
        self.assertIsNotNone(payout.voided_at)

    def test_audit_of_order_shows_its_own_payment(self):
        self.open_shift()
        first = self.new_order()
        second = self.new_order(plate="В777ОР99")
        self.make_ready(second)
        self.pay(second)
        self.login("owner")
        for order, count in ((first, 0), (second, 1)):
            entries = self.client.get(f"/audit/orders/{order.pk}/").context["entries"]
            self.assertEqual(sum(e.table_name == "payments" for e in entries), count)

    def test_photos_are_served_to_staff_only(self):
        with tempfile.TemporaryDirectory() as root, override_settings(MEDIA_ROOT=root):
            (Path(root) / "car.jpg").write_bytes(b"jpg")
            response = self.client.get("/media/car.jpg")
            self.assertEqual(b"".join(response.streaming_content), b"jpg")
            self.client.logout()
            self.assertEqual(self.client.get("/media/car.jpg").status_code, 302)


@override_settings(
    EMAIL_ENABLED=True, EMAIL_HOST="smtp.example.org", DEFAULT_FROM_EMAIL="crm@example.org",
    SHIFT_REPORT_RECIPIENTS=["owner@example.org"], SHIFT_GATE_MODE="strict",
)
class ShiftMailTests(CrmDayTestCase):
    def close(self):
        self.open_shift()
        with self.captureOnCommitCallbacks(execute=True):
            self.post("/shifts/close/", {"actual_cash": "0"}, "закрыта")

    def test_report_is_sent(self):
        with patch("apps.shifts.notifications.threading.Thread") as thread:
            self.close()
            kwargs = thread.call_args.kwargs
        kwargs["target"](*kwargs["args"])
        self.assertEqual(mail.outbox[0].to, ["owner@example.org"])
        self.assertIn("Расхождение: 0.00 ₽", mail.outbox[0].body)

    def test_mail_failure_does_not_break_closing(self):
        with patch("apps.shifts.notifications.send_mail", side_effect=OSError("нет сети")):
            self.close()
        self.assertFalse(WorkShift.objects.filter(status="open").exists())



@override_settings(SHIFT_GATE_MODE="strict", EMAIL_ENABLED=False)
class RefundButtonsTests(CrmDayTestCase):
    def test_refund_only_while_order_shift_is_open(self):
        self.open_shift()
        order = self.new_order()
        self.make_ready(order)
        self.pay(order)
        self.login("owner")
        page = self.client.get(f"/orders/{order.pk}/")
        self.assertContains(page, "Вернуть деньги клиенту")
        self.assertNotContains(page, "Смена этого заказа уже закрыта")

        self.login("manager")
        self.post("/shifts/close/", {"actual_cash": "1000"}, "закрыта")
        self.login("owner")
        page = self.client.get(f"/orders/{order.pk}/")
        self.assertNotContains(page, "Вернуть деньги клиенту")
        self.assertNotContains(page, "Исправить оплату")
        self.assertContains(page, "Смена этого заказа уже закрыта")


@override_settings(SHIFT_GATE_MODE="strict", EMAIL_ENABLED=False)
class ManagerPayrollLimitsTests(CrmDayTestCase):
    def test_manager_only_gives_advance_and_sees_no_payroll(self):
        from apps.payroll.models import EmployeePayout

        shift = self.open_shift()
        order = self.new_order()
        self.make_ready(order)
        self.pay(order)
        for url in ("/payroll/", "/payroll/reconciliation/"):
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
        reports = self.client.get("/reports/")
        self.assertNotContains(reports, "Выдано сотрудникам")
        self.assertNotContains(reports, "Кто сколько заработал")
        self.assertNotIn("Авансы всего", self.client.get("/reports/export.csv").content.decode("utf-8"))
        form = self.client.get("/payroll/new/")
        self.assertContains(form, "Выдать аванс")
        self.assertNotContains(form, "Кому сколько осталось")
        self.assertNotContains(form, f'value="{self.users["manager"].pk}"')

        washer = self.users["washer"]
        self.post("/payroll/new/", {"employee": washer.pk, "payout_type": "advance", "amount": "200"}, "Аванс washer")
        # Зарплату и выплату себе менеджер записать не может, даже подделав запрос.
        self.client.post("/payroll/new/", {"employee": washer.pk, "payout_type": "payroll", "amount": "300"})
        self.client.post("/payroll/new/", {"employee": self.users["manager"].pk, "payout_type": "advance", "amount": "300"})
        self.assertEqual(
            list(EmployeePayout.objects.values_list("employee__username", "payout_type", "amount")),
            [("washer", "advance", Decimal("200.00"))],
        )

        self.login("owner")
        self.assertContains(self.client.get("/payroll/reconciliation/"), "washer")
        self.assertContains(self.client.get("/reports/"), "Выдано сотрудникам")
        self.post("/payroll/new/", {"employee": washer.pk, "payout_type": "payroll", "amount": "100"}, "Выплата записан")
        self.assertEqual(EmployeePayout.objects.count(), 2)
