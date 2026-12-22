"""Прайс по классам машин: загрузка из Excel, цены «от» в заказе, выбор класса."""

from decimal import Decimal

from django.test import TestCase, override_settings

from apps.catalog.models import Service
from apps.catalog.price_import import (
    PriceRow,
    apply_rows,
    clean_name,
    parse_price,
    parse_special_cuts,
)
from apps.clients.models import Car
from apps.orders.models import Order
from apps.orders.test_full_day import CrmDayTestCase


class ParseTests(TestCase):
    def test_prices(self):
        self.assertEqual(parse_price(1200.0), (Decimal("1200.00"), False))
        self.assertEqual(parse_price("от 17000"), (Decimal("17000.00"), True))
        self.assertEqual(parse_price(" от 8000"), (Decimal("8000.00"), True))
        self.assertEqual(parse_price("От 7 900"), (Decimal("7900.00"), True))
        self.assertIsNone(parse_price(""))
        self.assertIsNone(parse_price(0))

    def test_names(self):
        self.assertEqual(clean_name("ОПОЛАСКИВАНИЕ С ПЕНОЙ,без сушки"), "Ополаскивание с пеной, без сушки")
        self.assertEqual(clean_name("ощистка от шерсти животных"), "Очистка от шерсти животных")
        self.assertEqual(clean_name("снятие  насекомых "), "Снятие насекомых")

    def test_special_cuts(self):
        self.assertEqual(parse_special_cuts("Предпродажная подготовка: 10/30"),
                         [("предпродажная подготовка", Decimal("10"), Decimal("30"))])


class ApplyTests(TestCase):
    def rows(self, complex_price=Decimal("2000")):
        same = (Decimal("1000.00"), False)
        return [
            PriceRow("Комплекс", "Мойка", {1: (complex_price, False), 2: (Decimal("2200"), False),
                                          3: (Decimal("2300"), False), 4: (Decimal("2400"), False),
                                          5: (Decimal("2500"), False)}),
            PriceRow("Двухфазная мойка", "Мойка", {n: same for n in range(1, 6)}),
            PriceRow("Мойка мотоцикла", "Мото и вело", {1: (Decimal("1600"), False)}),
            PriceRow("Предпродажная подготовка", "Полировка и защита",
                     {n: (Decimal(30000 + 1000 * n), True) for n in range(1, 6)}),
        ]

    def test_classes_and_cuts(self):
        result = apply_rows(self.rows(), manager_cut=Decimal("10"), washer_cut=Decimal("25"),
                            special=parse_special_cuts("Предпродажная подготовка: 10/30"))
        self.assertEqual(result.created, 5 + 1 + 1 + 5)
        self.assertIsNone(Service.objects.get(name="Двухфазная мойка").car_class)
        self.assertIsNone(Service.objects.get(name="Мойка мотоцикла").car_class)
        third = Service.objects.get(name="Комплекс", car_class=3)
        self.assertEqual((third.price, third.washer_cut), (Decimal("2300.00"), Decimal("25.00")))
        prep = Service.objects.get(name="Предпродажная подготовка", car_class=2)
        self.assertTrue(prep.price_is_minimum)
        self.assertEqual(prep.washer_cut, Decimal("30.00"))

    def test_reimport_updates_price_keeps_cuts(self):
        apply_rows(self.rows(), manager_cut=Decimal("10"), washer_cut=Decimal("25"))
        Service.objects.filter(name="Комплекс", car_class=1).update(washer_cut=40)
        result = apply_rows(self.rows(Decimal("2100")), manager_cut=Decimal("10"), washer_cut=Decimal("25"))
        self.assertEqual((result.created, result.updated), (0, 1))
        first = Service.objects.get(name="Комплекс", car_class=1)
        self.assertEqual((first.price, first.washer_cut), (Decimal("2100.00"), Decimal("40.00")))


@override_settings(SHIFT_GATE_MODE="strict", EMAIL_ENABLED=False)
class OrderPricingTests(CrmDayTestCase):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.wash2 = Service.objects.create(name="Мойка кузова", type_of_service="Мойка", car_class=2,
                                           price=1300, manager_cut=10, washer_cut=25)
        cls.wash3 = Service.objects.create(name="Мойка кузова", type_of_service="Мойка", car_class=3,
                                           price=1400, manager_cut=10, washer_cut=25)
        cls.dry2 = Service.objects.create(name="Химчистка салона", type_of_service="Химчистка", car_class=2,
                                          price=18000, price_is_minimum=True, manager_cut=10, washer_cut=25)

    def test_order_with_minimum_price(self):
        self.open_shift()
        page = self.client.get("/orders/new/")
        self.assertContains(page, "Класс машины")
        self.assertContains(page, "от 18")

        self.post("/orders/new/", self.order_data([self.wash2.pk, self.dry2.pk]), "Впишите цену")
        self.post("/orders/new/", self.order_data([self.wash2.pk, self.dry2.pk], price="15000"), "не может быть меньше")
        self.post("/orders/new/", self.order_data([self.wash2.pk, self.wash3.pk]), "разных классов")
        self.assertFalse(Order.objects.exists())

        self.post("/orders/new/", self.order_data([self.wash2.pk, self.dry2.pk], price="20\u00a0500"), "создан")
        order = Order.objects.get()
        line = order.order_services.get(service=self.dry2)
        self.assertEqual(line.unit_price, Decimal("20500.00"))
        self.assertEqual(Car.objects.get().category, "2 класс")
        self.assertContains(self.client.get(f"/orders/{order.pk}/"), "20\u00a0500")

        # Изменение заказа: цена подставляется, её можно поправить.
        edit = self.client.get(f"/orders/{order.pk}/edit/")
        self.assertContains(edit, 'value="20500"')
        data = {
            "client": order.client_id, "car": order.car_id, "box": self.box.pk, "car_class": "2",
            "services": [self.wash2.pk, self.dry2.pk], "washers": [self.users["washer"].pk],
            f"price_{self.dry2.pk}": "21000", "updated_at": edit.context["form"].initial.get("updated_at") or "",
        }
        self.post(f"/orders/{order.pk}/edit/", data, "сохранён")
        line = order.order_services.get(service=self.dry2)
        self.assertEqual(line.unit_price, Decimal("21000.00"))

        self.make_ready(order)
        self.pay(order, "22300.00")
        order.refresh_from_db()
        self.assertEqual(order.total_at_close, Decimal("22300.00"))
        self.assertEqual(order.washer_pool_at_close, Decimal("5575.00"))
        line = order.order_services.get(service=self.dry2)
        self.assertEqual(line.unit_price_at_close, Decimal("21000.00"))

    def order_data(self, services, price=None):
        data = {
            "client_mode": "new", "new_client_name": "Иван", "phone_entry_mode": "phone_ru",
            "plate_entry_mode": "plate_ru", "new_car_plate": "А123ВС77", "box": self.box.pk,
            "car_class": "2", "services": services, "washers": [self.users["washer"].pk],
        }
        if price is not None:
            data[f"price_{self.dry2.pk}"] = price
        return data


@override_settings(SHIFT_GATE_MODE="strict", EMAIL_ENABLED=False)
class DiscountPayrollTests(CrmDayTestCase):
    def pool_with(self, payroll_base, plate):
        from apps.catalog.models import Discount

        discount = Discount.objects.create(name_of_discount=f"Акция {plate}", percentage=10, payroll_base=payroll_base)
        order = self.new_order(plate=plate, discount=discount.pk)
        self.make_ready(order)
        self.pay(order, "900.00")
        order.refresh_from_db()
        return order.washer_pool_at_close, order.manager_pool_at_close

    def test_payroll_base(self):
        self.open_shift()
        # Комплекс 1 000 ₽: мойщик 30%, менеджер 5%, скидка 10%.
        self.assertEqual(self.pool_with("gross", "А111АА77"), (Decimal("300.00"), Decimal("50.00")))
        self.assertEqual(self.pool_with("net", "В222ВВ77"), (Decimal("270.00"), Decimal("45.00")))
        page = self.client.get("/orders/new/")
        self.assertContains(page, "уменьшает доли сотрудников")
