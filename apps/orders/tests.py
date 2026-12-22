from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.db import IntegrityError
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from apps.orders.models import Order
from apps.orders.pricing import (
    order_manager_compensation_pool_from_gross,
    order_total_amount,
    order_washer_compensation_pool_from_gross,
    order_washer_earnings_for_user,
)
from apps.orders.services import (
    OrderWorkflowService,
    _validate_discount_policy,
    can_transition_status,
    next_status_choices_for,
)
from apps.orders.anpr import AnprClient, _extract_confidence, _extract_plate, _safe_normalize_plate
from apps.orders.photo_services import _autofill_mode, _to_decimal


def _user(role_name: str | None, *, superuser: bool = False, pk: int = 1):
    u = MagicMock()
    u.is_superuser = superuser
    u.pk = pk
    u.role = MagicMock()
    u.role.name = role_name
    return u


def _order(status: str, *, washer_ids: tuple[int, ...] = ()):
    o = MagicMock()
    o.status = status
    o.pk = 10

    def filter_mock(**kwargs):
        pk = kwargs.get("pk")
        m = MagicMock()
        m.exists.return_value = pk in washer_ids
        return m

    o.washers.filter.side_effect = filter_mock
    return o


class StatusTransitionRulesTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        self._rev_pay_patcher = patch(
            "apps.orders.services._order_has_revenue_payment",
            return_value=False,
        )
        self._rev_pay_patcher.start()

    def tearDown(self):
        self._rev_pay_patcher.stop()
        super().tearDown()

    def test_manager_can_advance_pending(self):
        order = _order(Order.Status.PENDING)
        user = _user("manager")
        self.assertTrue(can_transition_status(user, order, Order.Status.IN_PROGRESS))

    def test_washer_assigned_can_start(self):
        order = _order(Order.Status.PENDING, washer_ids=(1,))
        user = _user("washer", pk=1)
        self.assertTrue(can_transition_status(user, order, Order.Status.IN_PROGRESS))

    def test_washer_not_assigned_cannot_start(self):
        order = _order(Order.Status.PENDING, washer_ids=(2,))
        user = _user("washer", pk=1)
        self.assertFalse(can_transition_status(user, order, Order.Status.IN_PROGRESS))

    def test_no_ready_to_closed_in_step3_pipeline(self):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        user = _user("manager")
        self.assertFalse(can_transition_status(user, order, Order.Status.CLOSED))

    def test_next_choices_respects_role(self):
        order = _order(Order.Status.PENDING, washer_ids=(1,))
        washer = _user("washer", pk=1)
        choices = next_status_choices_for(washer, order)
        self.assertEqual(choices, [(Order.Status.IN_PROGRESS, "В работе")])

    def test_washer_cannot_advance_if_revenue_payment_recorded(self):
        order = _order(Order.Status.IN_PROGRESS, washer_ids=(1,))
        user = _user("washer", pk=1)
        with patch("apps.orders.services._order_has_revenue_payment", return_value=True):
            self.assertFalse(
                can_transition_status(user, order, Order.Status.READY_FOR_PAYMENT),
            )
            self.assertEqual(next_status_choices_for(user, order), [])

    def test_manager_can_advance_even_if_revenue_payment_anomaly(self):
        order = _order(Order.Status.IN_PROGRESS)
        user = _user("manager")
        with patch("apps.orders.services._order_has_revenue_payment", return_value=True):
            self.assertTrue(
                can_transition_status(user, order, Order.Status.READY_FOR_PAYMENT),
            )


class OrderPricingTests(SimpleTestCase):
    def test_calculates_total_with_percentage_discount(self):
        order = SimpleNamespace(
            order_services=SimpleNamespace(
                all=lambda: [
                    SimpleNamespace(service=SimpleNamespace(price=Decimal("100.00")), quantity=2),
                    SimpleNamespace(service=SimpleNamespace(price=Decimal("50.00")), quantity=1),
                ]
            ),
            discount=SimpleNamespace(percentage=Decimal("10.00")),
        )
        self.assertEqual(order_total_amount(order), Decimal("225.00"))

    def test_total_not_below_zero(self):
        order = SimpleNamespace(
            order_services=SimpleNamespace(
                all=lambda: [SimpleNamespace(service=SimpleNamespace(price=Decimal("100.00")), quantity=1)]
            ),
            discount=SimpleNamespace(percentage=Decimal("150.00")),
        )
        self.assertEqual(order_total_amount(order), Decimal("0.00"))

    def test_closed_order_total_uses_snapshot_after_catalog_changes(self):
        order = SimpleNamespace(
            gross_subtotal_at_close=Decimal("250.00"),
            discount_amount_at_close=Decimal("25.00"),
            total_at_close=Decimal("225.00"),
            order_services=SimpleNamespace(all=lambda: []),
        )
        self.assertEqual(order_total_amount(order), Decimal("225.00"))

    def test_employee_pools_from_gross_ignore_customer_discount(self):
        svc = SimpleNamespace(
            price=Decimal("200.00"),
            washer_cut=Decimal("30.00"),
            manager_cut=Decimal("10.00"),
        )
        line = SimpleNamespace(service=svc, quantity=1)
        order = SimpleNamespace(
            discount=SimpleNamespace(percentage=Decimal("10.00")),
            order_services=SimpleNamespace(all=lambda: [line]),
        )
        self.assertEqual(order_total_amount(order), Decimal("180.00"))
        self.assertEqual(order_washer_compensation_pool_from_gross(order), Decimal("60.00"))
        self.assertEqual(order_manager_compensation_pool_from_gross(order), Decimal("20.00"))
        u1 = MagicMock(pk=1)
        u2 = MagicMock(pk=2)
        order.washers = MagicMock()
        order.washers.all.return_value = [u1, u2]
        self.assertEqual(order_washer_earnings_for_user(order, u1), Decimal("30.00"))
        self.assertEqual(order_washer_earnings_for_user(order, u2), Decimal("30.00"))

    def test_washer_earnings_use_snapshot_when_closed_columns_set(self):
        u = MagicMock(pk=1)
        order = SimpleNamespace(
            washer_pool_at_close=Decimal("100.00"),
            washers=MagicMock(),
        )
        order.washers.all.return_value = [u]
        self.assertEqual(order_washer_earnings_for_user(order, u), Decimal("100.00"))

    def test_washer_not_assigned_gets_zero(self):
        svc = SimpleNamespace(price=Decimal("100.00"), washer_cut=Decimal("50.00"))
        line = SimpleNamespace(service=svc, quantity=1)
        order = SimpleNamespace(
            discount=None,
            order_services=SimpleNamespace(all=lambda: [line]),
        )
        u_on = MagicMock(pk=1)
        u_off = MagicMock(pk=99)
        order.washers = MagicMock()
        order.washers.all.return_value = [u_on]
        self.assertEqual(order_washer_earnings_for_user(order, u_off), Decimal("0.00"))


class DiscountPolicyTests(SimpleTestCase):
    def test_manager_can_apply_any_discount_if_reason_not_required(self):
        manager = _user("manager")
        discount = SimpleNamespace(percentage=100, type_of_discount="promo")
        _validate_discount_policy(manager, discount, "Свободный комментарий")

    def test_owner_can_apply_any_discount(self):
        owner = _user("owner")
        discount = SimpleNamespace(percentage=100, type_of_discount="requires_reason")
        _validate_discount_policy(owner, discount, "")

    def test_manager_must_provide_reason_for_marked_discount(self):
        manager = _user("manager")
        discount = SimpleNamespace(percentage=100, type_of_discount="requires_reason")
        with self.assertRaisesMessage(ValidationError, "обязан указать причину"):
            _validate_discount_policy(manager, discount, "")

    def test_manager_can_apply_marked_discount_with_reason_prefix(self):
        manager = _user("manager")
        discount = SimpleNamespace(percentage=100, type_of_discount="owner_approval")
        _validate_discount_policy(manager, discount, "Причина скидки: VIP-клиент")


class OrderCreateRaceHandlingTests(SimpleTestCase):
    @patch("apps.orders.services.OrderWorkflowService._create_order_core")
    @patch("apps.orders.services.Car.objects.create")
    @patch("apps.orders.services.Client.objects.create")
    def test_create_order_new_client_handles_duplicate_plate_integrity_error(
        self,
        client_create,
        car_create,
        _create_order_core,
    ):
        client_create.return_value = MagicMock(pk=1)
        car_create.side_effect = IntegrityError("duplicate key value")

        with self.assertRaisesMessage(ValidationError, "госномером уже есть в базе"):
            OrderWorkflowService.create_order_new_client.__wrapped__(
                user=_user("manager"),
                full_name="Иван",
                phone="+79990000000",
                license_plate="A123AA77",
                car_model="Rio",
                car_category="sedan",
                box=MagicMock(),
                discount=None,
                comment="",
                service_ids=[1],
                washer_ids=[1],
            )


class AnprHelpersTests(SimpleTestCase):
    def test_extract_plate_from_root_fields(self):
        payload = {"license_plate": "А123ВС77", "confidence": 0.87}
        self.assertEqual(_extract_plate(payload), "А123ВС77")
        self.assertEqual(_extract_confidence(payload), 0.87)

    def test_extract_plate_from_nested_result(self):
        payload = {"result": {"plate": "A123BC77", "confidence": "0.95"}}
        self.assertEqual(_extract_plate(payload), "A123BC77")
        self.assertEqual(_extract_confidence(payload), 0.95)

    def test_safe_normalize_plate_returns_empty_for_invalid_number(self):
        self.assertEqual(_safe_normalize_plate("???"), "")


class PhotoMetaHelpersTests(SimpleTestCase):
    def test_to_decimal_rounds_confidence(self):
        self.assertEqual(str(_to_decimal(0.912345)), "0.9123")

    def test_autofill_mode_existing_when_car_matched(self):
        self.assertEqual(_autofill_mode(matched=True, plate="A123BC77"), "existing")

    def test_autofill_mode_new_client_when_plate_recognized_but_not_matched(self):
        self.assertEqual(_autofill_mode(matched=False, plate="A123BC77"), "new_client")

    def test_autofill_mode_none_when_no_plate(self):
        self.assertEqual(_autofill_mode(matched=False, plate=""), "none")


class AnprClientTests(SimpleTestCase):
    @patch("apps.orders.anpr.request.urlopen")
    @patch("apps.orders.anpr.settings")
    def test_recognize_sends_bearer_token_and_parses_response(self, settings_mock, urlopen_mock):
        settings_mock.ANPR_ENABLED = True
        settings_mock.ANPR_API_URL = "http://anpr:8081/recognize"
        settings_mock.ANPR_API_TOKEN = "token-123"
        settings_mock.ANPR_TIMEOUT_SEC = 3

        response = MagicMock()
        response.read.return_value = b'{"plate":"A123BC77","confidence":0.93}'
        urlopen_mock.return_value.__enter__.return_value = response

        result = AnprClient().recognize(
            image_bytes=b"fake-image-bytes",
            filename="car.jpg",
            content_type="image/jpeg",
        )
        self.assertEqual(result.plate_normalized, "A123BC77")
        self.assertEqual(result.confidence, 0.93)

        called_req = urlopen_mock.call_args.args[0]
        self.assertEqual(called_req.headers.get("Authorization"), "Bearer token-123")

    @patch("apps.orders.anpr.settings")
    def test_recognize_returns_empty_result_when_disabled(self, settings_mock):
        settings_mock.ANPR_ENABLED = False
        settings_mock.ANPR_API_URL = ""
        settings_mock.ANPR_API_TOKEN = ""
        settings_mock.ANPR_TIMEOUT_SEC = 8

        result = AnprClient().recognize(
            image_bytes=b"fake-image-bytes",
            filename="car.jpg",
            content_type="image/jpeg",
        )
        self.assertEqual(result.plate_normalized, "")
        self.assertIsNone(result.confidence)
