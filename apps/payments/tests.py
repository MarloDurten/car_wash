from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase, override_settings

from apps.orders.models import Order
from apps.payments.views import CloseOrderWithPaymentView, ReopenClosedOrderView
from apps.payments.services import PaymentWorkflowService


def _user(role_name: str | None, *, superuser: bool = False):
    u = MagicMock()
    u.is_superuser = superuser
    u.role = MagicMock()
    u.role.name = role_name
    return u


def _order(status: str):
    o = MagicMock()
    o.status = status
    o.shift_id = 1
    return o


@override_settings(SHIFT_GATE_MODE="off")
class PaymentWorkflowServiceTests(SimpleTestCase):
    def _call_service(self, *, open_shift_pk: int | None = 1, **kwargs):
        open_shift = MagicMock(pk=open_shift_pk) if open_shift_pk is not None else None
        with patch("apps.payments.services.ShiftService.get_open_shift", return_value=open_shift):
            return PaymentWorkflowService.confirm_payment_and_close.__wrapped__(**kwargs)

    @patch.object(PaymentWorkflowService, "_freeze_order_service_line_subtotals")
    @patch("apps.payments.services.Payment.objects.create")
    @patch("apps.orders.models.OrderService.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_manager_can_confirm_and_close(self, order_objects, os_filter, payment_create, _freeze):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        order.pk = 1
        order.discount = None
        line = SimpleNamespace(
            service=SimpleNamespace(
                price=Decimal("100.00"),
                washer_cut=Decimal("15.00"),
                manager_cut=Decimal("5.00"),
            ),
            quantity=1,
        )
        order.order_services = MagicMock()
        order.order_services.all.return_value = [line]
        chain = MagicMock()
        chain.select_for_update.return_value = chain
        chain.select_related.return_value = chain
        chain.prefetch_related.return_value = chain
        chain.get.return_value = order
        order_objects.select_for_update.return_value = chain
        os_filter.return_value.select_related.return_value.select_for_update.return_value = []

        user = _user("manager")
        payment_create.return_value = MagicMock(pk=42)

        payment = self._call_service(
            order=order,
            user=user,
            amount=Decimal("100.00"),
            payment_type="cash",
            payment_method="касса",
        )

        self.assertEqual(payment.pk, 42)
        payment_create.assert_called_once()
        self.assertEqual(order.status, Order.Status.CLOSED)
        self.assertEqual(order.gross_subtotal_at_close, Decimal("100.00"))
        self.assertEqual(order.washer_pool_at_close, Decimal("15.00"))
        self.assertEqual(order.manager_pool_at_close, Decimal("5.00"))
        order.save.assert_called_once()

    @patch.object(PaymentWorkflowService, "_freeze_order_service_line_subtotals")
    @patch("apps.orders.models.OrderService.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_amount_must_match_order_total(self, order_objects, os_filter, _freeze):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        order.pk = 1
        order.discount = None
        line = SimpleNamespace(
            service=SimpleNamespace(
                price=Decimal("100.00"),
                washer_cut=Decimal("15.00"),
                manager_cut=Decimal("5.00"),
            ),
            quantity=1,
        )
        order.order_services = MagicMock()
        order.order_services.all.return_value = [line]
        chain = MagicMock()
        chain.select_for_update.return_value = chain
        chain.select_related.return_value = chain
        chain.prefetch_related.return_value = chain
        chain.get.return_value = order
        order_objects.select_for_update.return_value = chain
        os_filter.return_value.select_related.return_value.select_for_update.return_value = []

        user = _user("manager")
        with self.assertRaises(ValidationError):
            self._call_service(
                order=order,
                user=user,
                amount=Decimal("99.00"),
                payment_type="cash",
                payment_method="касса",
            )

    def test_washer_cannot_confirm_payment(self):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        user = _user("washer")
        with self.assertRaises(PermissionDenied):
            self._call_service(
                order=order,
                user=user,
                amount=Decimal("500.00"),
                payment_type="card",
                payment_method="терминал",
            )

    @patch("apps.orders.models.OrderService.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_cannot_close_order_in_wrong_status(self, order_objects, os_filter):
        order = _order(Order.Status.IN_PROGRESS)
        order.pk = 42
        chain = MagicMock()
        chain.select_for_update.return_value = chain
        chain.select_related.return_value = chain
        chain.prefetch_related.return_value = chain
        chain.get.return_value = order
        order_objects.select_for_update.return_value = chain
        os_filter.return_value.select_related.return_value.select_for_update.return_value = []
        user = _user("manager")
        with self.assertRaises(ValidationError):
            self._call_service(
                order=order,
                user=user,
                amount=Decimal("800.00"),
                payment_type="card",
                payment_method="терминал",
            )

    def test_cannot_close_with_non_positive_amount(self):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        user = _user("owner")
        with self.assertRaises(ValidationError):
            self._call_service(
                order=order,
                user=user,
                amount=Decimal("0"),
                payment_type="cash",
                payment_method="",
            )

    def test_only_owner_can_reopen_closed_order(self):
        order = _order(Order.Status.CLOSED)
        manager = _user("manager")
        with self.assertRaises(PermissionDenied):
            PaymentWorkflowService.reopen_closed_order.__wrapped__(
                order=order,
                user=manager,
                reason="Ошибочное закрытие",
            )

    @patch("apps.payments.services.ShiftService.get_open_shift", return_value=MagicMock(pk=1))
    @patch("apps.payments.services.EmployeePayoutAccrualLine.objects.filter")
    @patch("apps.payments.services.AuditLog.objects.create")
    @patch("apps.payments.services.Payment.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_reopen_voids_payments_and_clears_compensation_snapshots(
        self,
        order_objects,
        pay_filter,
        _audit_create,
        payout_lines_filter,
        _get_open_shift,
    ):
        order = _order(Order.Status.CLOSED)
        order.pk = 7
        order.gross_subtotal_at_close = Decimal("100.00")
        order.washer_pool_at_close = Decimal("10.00")
        order.manager_pool_at_close = Decimal("5.00")
        order_objects.select_for_update.return_value.get.return_value = order
        payout_lines_filter.return_value.exists.return_value = False
        qs = MagicMock()
        pay_filter.return_value = qs
        owner = _user("owner")
        PaymentWorkflowService.reopen_closed_order.__wrapped__(
            order=order,
            user=owner,
            reason="Ошибочное закрытие",
        )
        pay_filter.assert_called_once_with(order_id=7, is_advance=False)
        qs.update.assert_called_once_with(is_voided=True)
        self.assertEqual(order.status, Order.Status.READY_FOR_PAYMENT)
        self.assertIsNone(order.gross_subtotal_at_close)
        self.assertIsNone(order.washer_pool_at_close)
        self.assertIsNone(order.manager_pool_at_close)
        self.assertIsNone(order.discount_amount_at_close)
        self.assertIsNone(order.total_at_close)

    @patch("apps.orders.models.OrderService.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_cannot_confirm_payment_for_order_without_shift_without_open_shift(
        self,
        order_objects,
        os_filter,
    ):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        order.pk = 100
        order.shift_id = None
        order.discount = None
        line = SimpleNamespace(
            service=SimpleNamespace(
                price=Decimal("100.00"),
                washer_cut=Decimal("15.00"),
                manager_cut=Decimal("5.00"),
            ),
            quantity=1,
        )
        order.order_services = MagicMock()
        order.order_services.all.return_value = [line]
        chain = MagicMock()
        chain.select_for_update.return_value = chain
        chain.select_related.return_value = chain
        chain.prefetch_related.return_value = chain
        chain.get.return_value = order
        order_objects.select_for_update.return_value = chain
        os_filter.return_value.select_related.return_value.select_for_update.return_value = []
        with self.assertRaisesMessage(ValidationError, "привязан к открытой смене"):
            self._call_service(
                open_shift_pk=None,
                order=order,
                user=_user("manager"),
                amount=Decimal("100.00"),
                payment_type="cash",
                payment_method="касса",
            )

    @patch.object(PaymentWorkflowService, "_freeze_order_service_line_subtotals")
    @patch("apps.payments.services.Payment.objects.create")
    @patch("apps.orders.models.OrderService.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_confirm_payment_keeps_order_in_its_current_shift(
        self,
        order_objects,
        os_filter,
        payment_create,
        _freeze,
    ):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        order.pk = 101
        order.shift_id = 9
        order.discount = None
        line = SimpleNamespace(
            service=SimpleNamespace(
                price=Decimal("100.00"),
                washer_cut=Decimal("15.00"),
                manager_cut=Decimal("5.00"),
            ),
            quantity=1,
        )
        order.order_services = MagicMock()
        order.order_services.all.return_value = [line]
        chain = MagicMock()
        chain.select_for_update.return_value = chain
        chain.select_related.return_value = chain
        chain.prefetch_related.return_value = chain
        chain.get.return_value = order
        order_objects.select_for_update.return_value = chain
        os_filter.return_value.select_related.return_value.select_for_update.return_value = []
        payment_create.return_value = MagicMock(pk=55)

        payment = self._call_service(
            open_shift_pk=9,
            order=order,
            user=_user("manager"),
            amount=Decimal("100.00"),
            payment_type="cash",
            payment_method="касса",
        )

        self.assertEqual(payment.pk, 55)
        self.assertEqual(order.shift_id, 9)

    @patch("apps.orders.models.OrderService.objects.filter")
    @patch("apps.payments.services.Order.objects")
    def test_confirm_payment_rejects_order_from_another_shift(self, order_objects, os_filter):
        order = _order(Order.Status.READY_FOR_PAYMENT)
        order.pk = 102
        order.shift_id = 2
        order.discount = None
        order.order_services = MagicMock()
        order.order_services.all.return_value = []
        chain = MagicMock()
        chain.select_for_update.return_value = chain
        chain.get.return_value = order
        order_objects.select_for_update.return_value = chain
        os_filter.return_value.select_related.return_value.select_for_update.return_value = []

        with self.assertRaises(ValidationError):
            self._call_service(
                open_shift_pk=9,
                order=order,
                user=_user("manager"),
                amount=Decimal("100.00"),
                payment_type="cash",
                payment_method="cashdesk",
            )
        self.assertEqual(order.shift_id, 2)

    @patch("apps.payments.services.EmployeePayoutAccrualLine.objects.filter")
    @patch("apps.payments.services.Order.objects")
    @patch("apps.payments.services.ShiftService.get_open_shift")
    def test_reopen_blocked_when_payouts_exist(self, get_open_shift, order_objects, payout_lines_filter):
        order = _order(Order.Status.CLOSED)
        order.pk = 8
        order.shift_id = 1
        order_objects.select_for_update.return_value.get.return_value = order
        payout_lines_filter.return_value.exists.return_value = True
        get_open_shift.return_value = MagicMock(pk=1)

        with self.assertRaisesMessage(ValidationError, "уже выплачена зарплата"):
            PaymentWorkflowService.reopen_closed_order.__wrapped__(
                order=order,
                user=_user("owner"),
                reason="Возврат по ошибке",
            )


class PaymentsViewsSecurityTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()
        self.user = _user("manager")
        self.user.is_authenticated = True

    @patch("apps.payments.views.redirect", return_value=HttpResponse("ok"))
    @patch("apps.payments.views.messages.error")
    @patch("apps.payments.views.CloseOrderPaymentForm")
    @patch("apps.payments.views.get_object_or_404")
    @patch("apps.payments.views.orders_queryset_for_user")
    def test_close_view_fetches_order_from_scoped_queryset(
        self,
        scoped_qs,
        get_obj,
        close_form,
        _msg_error,
        _redirect,
    ):
        request = self.factory.post("/orders/10/close/", data={})
        request.user = self.user
        scope = MagicMock()
        scoped_qs.return_value = scope
        get_obj.return_value = MagicMock(pk=10)
        close_form.return_value.is_valid.return_value = False

        response = CloseOrderWithPaymentView().post(request, order_id=10)

        self.assertEqual(response.status_code, 200)
        scoped_qs.assert_called_once_with(self.user)
        get_obj.assert_called_once_with(scope, pk=10)

    @patch("apps.payments.views.redirect", return_value=HttpResponse("ok"))
    @patch("apps.payments.views.messages.error")
    @patch("apps.payments.views.ReopenOrderForm")
    @patch("apps.payments.views.get_object_or_404")
    @patch("apps.payments.views.orders_queryset_for_user")
    def test_reopen_view_fetches_order_from_scoped_queryset(
        self,
        scoped_qs,
        get_obj,
        reopen_form,
        _msg_error,
        _redirect,
    ):
        request = self.factory.post("/orders/11/reopen/", data={})
        request.user = self.user
        scope = MagicMock()
        scoped_qs.return_value = scope
        get_obj.return_value = MagicMock(pk=11)
        reopen_form.return_value.is_valid.return_value = False

        response = ReopenClosedOrderView().post(request, order_id=11)

        self.assertEqual(response.status_code, 200)
        scoped_qs.assert_called_once_with(self.user)
        get_obj.assert_called_once_with(scope, pk=11)
