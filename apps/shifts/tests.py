from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import SimpleTestCase, override_settings

from apps.shifts.gate import ensure_shift_gate
from apps.shifts.services import ShiftService


class ShiftGateTests(SimpleTestCase):
    @override_settings(SHIFT_GATE_MODE="off")
    def test_gate_off_allows_without_shift(self):
        user = MagicMock(is_superuser=False, pk=1)
        ensure_shift_gate(user)

    @override_settings(SHIFT_GATE_MODE="strict")
    @patch("apps.shifts.gate.ShiftService.get_open_shift", return_value=None)
    def test_gate_strict_blocks_without_shift(self, _get):
        user = MagicMock(is_superuser=False, pk=1)
        with self.assertRaises(ValidationError):
            ensure_shift_gate(user)

    @override_settings(SHIFT_GATE_MODE="warn")
    @patch("apps.shifts.gate.ShiftService.get_open_shift", return_value=None)
    def test_gate_warn_allows_without_shift(self, _get):
        user = MagicMock(is_superuser=False, pk=1)
        ensure_shift_gate(user)

    @override_settings(SHIFT_GATE_MODE="strict")
    @patch("apps.shifts.gate.is_washer", return_value=True)
    @patch("apps.shifts.gate.is_user_on_open_shift", return_value=False)
    @patch("apps.shifts.gate.ShiftService.get_open_shift")
    def test_gate_strict_washer_not_on_shift(self, get_open, _on_shift, _washer):
        get_open.return_value = MagicMock(pk=1)
        user = MagicMock(is_superuser=False, pk=2)
        with self.assertRaises(PermissionDenied):
            ensure_shift_gate(user)

    @override_settings(SHIFT_GATE_MODE="strict")
    @patch("apps.shifts.gate.can_manage_orders", return_value=True)
    @patch("apps.shifts.gate.is_washer", return_value=False)
    @patch("apps.shifts.gate.is_user_on_open_shift", return_value=False)
    @patch("apps.shifts.gate.ShiftService.get_open_shift")
    def test_gate_strict_manager_not_on_shift(self, get_open, *_rest):
        get_open.return_value = MagicMock(pk=1)
        user = MagicMock(is_superuser=False, pk=3)
        with self.assertRaises(ValidationError):
            ensure_shift_gate(user)


class ShiftServiceTests(SimpleTestCase):
    @patch("apps.shifts.services.ShiftService.carry_over_unfinished_orders", return_value=0)
    @patch("apps.shifts.services.ShiftService.get_open_shift", return_value=None)
    @patch("apps.shifts.services.can_open_close_shift", return_value=True)
    @patch("apps.shifts.services.WorkShift.objects.create")
    @patch("apps.shifts.services.ShiftAttendance.objects.create")
    @patch("apps.shifts.services.User.objects.filter")
    def test_open_shift_creates_attendance(
        self, user_filter, att_create, shift_create, _can, _get_open, _carry_over
    ):
        manager = MagicMock(pk=10)
        shift = MagicMock(pk=1)
        shift_create.return_value = shift
        user_filter.return_value.values_list.return_value = []

        result = ShiftService.open_shift.__wrapped__(
            user=manager, washer_ids=[20, 21], manager_present=True
        )

        self.assertEqual(result, shift)
        self.assertGreaterEqual(att_create.call_count, 1)
        shift_create.assert_called_once()

    @patch("apps.shifts.services.ShiftService.get_open_shift")
    @patch("apps.shifts.services.can_open_close_shift", return_value=True)
    def test_open_shift_rejects_second_open(self, _can, get_open):
        get_open.return_value = MagicMock(pk=1)
        with self.assertRaises(ValidationError):
            ShiftService.open_shift.__wrapped__(
                user=MagicMock(pk=2), washer_ids=[], manager_present=True
            )

    @patch("apps.shifts.services.ShiftService.expected_revenue_for_shift")
    @patch("apps.shifts.services.ShiftService.expected_cash_for_shift")
    @patch("apps.shifts.services.transaction.on_commit")
    @patch("apps.shifts.services.ShiftService.count_unfinished", return_value=0)
    @patch("apps.shifts.services.can_open_close_shift", return_value=True)
    @patch("apps.shifts.services.WorkShift.objects.select_for_update")
    def test_close_shift_sets_cash_variance(self, sel, _can, _unfinished, _on_commit, expected_cash, expected_rev):
        shift = SimpleNamespace(
            pk=1,
            status="open",
            opened_at=None,
            closed_at=None,
            closed_by=None,
            expected_revenue=None,
            expected_cash=None,
            actual_cash=None,
            variance=None,
            close_comment="",
            save=MagicMock(),
        )
        chain = MagicMock()
        chain.get.return_value = shift
        sel.return_value = chain
        expected_rev.return_value = Decimal("1000.00")
        expected_cash.return_value = Decimal("990.00")
        user = MagicMock(pk=5)

        result = ShiftService.close_shift.__wrapped__(
            shift=shift,
            user=user,
            actual_cash=Decimal("995.00"),
            comment="Мелочь",
        )

        self.assertEqual(result.variance, Decimal("5.00"))
        self.assertEqual(result.expected_revenue, Decimal("1000.00"))
        self.assertEqual(result.expected_cash, Decimal("990.00"))
        self.assertEqual(result.status, "closed")
        shift.save.assert_called_once()

    @patch("apps.shifts.services.Payment.for_revenue")
    def test_expected_revenue_filters_by_shift_id(self, for_revenue):
        shift = SimpleNamespace(pk=9, opened_at=MagicMock(), status="open", closed_at=None)
        qs = MagicMock()
        for_revenue.return_value = qs
        qs.filter.return_value.aggregate.return_value = {"t": Decimal("123.45")}

        result = ShiftService.expected_revenue_for_shift(shift)

        self.assertEqual(result, Decimal("123.45"))
        qs.filter.assert_called_once()
        self.assertEqual(qs.filter.call_args.kwargs["order__shift_id"], 9)

    @patch("apps.shifts.services.CashOperation.objects.filter")
    @patch("apps.shifts.services.Payment.for_revenue")
    def test_expected_cash_filters_by_shift_and_cash_type(self, for_revenue, operations):
        operations.return_value.values.return_value.annotate.return_value = []
        shift = SimpleNamespace(pk=9, opened_at=MagicMock(), status="open", closed_at=None)
        qs = MagicMock()
        for_revenue.return_value = qs
        qs.filter.return_value.aggregate.return_value = {"t": Decimal("123.45")}

        result = ShiftService.expected_cash_for_shift(shift)

        self.assertEqual(result, Decimal("123.45"))
        self.assertEqual(qs.filter.call_args.kwargs["order__shift_id"], 9)
        self.assertEqual(qs.filter.call_args.kwargs["payment_type"], "cash")

    @patch("apps.shifts.services.Payment.for_revenue")
    @patch("apps.shifts.services.Order.objects.filter")
    def test_z_report_context_filters_payments_by_shift(self, order_filter, for_revenue):
        shift = SimpleNamespace(
            pk=7,
            opened_at=MagicMock(),
            status="closed",
            closed_at=MagicMock(),
            expected_revenue=Decimal("10.00"),
            expected_cash=Decimal("5.00"),
            actual_cash=Decimal("10.00"),
            variance=Decimal("0.00"),
            attendance=MagicMock(),
            cash_operations=MagicMock(),
        )
        shift.attendance.filter.return_value.select_related.return_value = []
        payments_qs = MagicMock()
        for_revenue.return_value.filter.return_value = payments_qs
        order_qs = MagicMock()
        order_filter.return_value = order_qs
        order_qs.count.return_value = 0
        order_qs.filter.return_value.count.return_value = 0

        ShiftService.z_report_context(shift)

        for_revenue.return_value.filter.assert_called_once()
        self.assertEqual(for_revenue.return_value.filter.call_args.kwargs["order__shift_id"], 7)
