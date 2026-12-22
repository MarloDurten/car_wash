from datetime import date
from unittest.mock import MagicMock, patch

from django.test import RequestFactory, SimpleTestCase

from .views import _parse_date, _report_bounds, _report_context, dashboard


class ReportsHelpersTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_parse_date_valid(self):
        self.assertEqual(_parse_date("2026-04-19"), date(2026, 4, 19))

    @patch("apps.accounts.views.timezone.localdate", return_value=date(2026, 4, 19))
    def test_report_bounds_swaps_inverted_dates(self, _localdate):
        request = self.factory.get("/reports/", {"date_from": "2026-04-20", "date_to": "2026-04-19"})
        date_from, date_to, _dt_from, _dt_to, _shift, _by_shift = _report_bounds(request)
        self.assertEqual(date_from, date(2026, 4, 19))
        self.assertEqual(date_to, date(2026, 4, 20))

    @patch("apps.accounts.views.AccrualService.reconciliation_rows", return_value=[])
    @patch("apps.accounts.views.payment_type_breakdown", return_value=[])
    @patch("apps.accounts.views.EmployeePayout.objects.for_analytics")
    @patch("apps.accounts.views.OrderService.objects.filter")
    @patch("apps.accounts.views.OrderWasher.objects.filter")
    @patch("apps.accounts.views.Payment.for_revenue")
    def test_report_context_filters_payments_by_shift_when_requested(
        self,
        for_revenue,
        _washer_filter,
        _service_filter,
        payouts_for_analytics,
        _payment_type_breakdown,
        _reconciliation_rows,
    ):
        payments_qs = MagicMock()
        for_revenue.return_value.filter.return_value = payments_qs
        payments_qs.values_list.return_value.distinct.return_value = []
        payments_qs.values.return_value.distinct.return_value.count.return_value = 0
        payments_qs.aggregate.return_value = {"total": 0}
        payouts_qs = MagicMock()
        payouts_for_analytics.return_value.filter.return_value = payouts_qs
        payouts_qs.filter.return_value.aggregate.return_value = {"t": 0}
        payouts_qs.values.return_value.annotate.return_value.order_by.return_value = []

        _report_context(MagicMock(), MagicMock(), report_shift=MagicMock(pk=55))

        payments_qs.filter.assert_called_once_with(order__shift_id=55)

    @patch("apps.accounts.views.render")
    @patch("apps.accounts.views.payment_type_breakdown", return_value=[])
    @patch("apps.accounts.views.Payment.for_revenue")
    @patch("apps.accounts.views.Order.objects")
    @patch("apps.accounts.views.ShiftService.attendance_usernames", return_value={"managers": [], "washers": []})
    @patch("apps.accounts.views.ShiftService.expected_revenue_for_shift", return_value=0)
    @patch("apps.accounts.views.ShiftService.get_open_shift")
    def test_dashboard_filters_shift_revenue_by_order_shift(
        self,
        get_open_shift,
        _expected_revenue,
        _attendance,
        order_objects,
        payment_for_revenue,
        _payment_breakdown,
        render_mock,
    ):
        request = self.factory.get("/dashboard/")
        request.user = MagicMock(is_authenticated=True, is_superuser=False)
        request.user.role = MagicMock()
        request.user.role.name = "manager"
        shift = MagicMock(pk=12, opened_at=MagicMock())
        get_open_shift.return_value = shift
        render_mock.side_effect = lambda _req, _tpl, ctx: ctx

        orders_qs = MagicMock()
        order_objects.filter.return_value = orders_qs
        orders_qs.values.return_value.annotate.return_value = []
        order_objects.select_related.return_value.filter.return_value.filter.return_value.order_by.return_value.__getitem__.return_value = []
        orders_qs.order_by.return_value.__getitem__.return_value = []
        payment_qs = MagicMock()
        payment_for_revenue.return_value.filter.return_value = payment_qs
        payment_qs.filter.return_value = payment_qs
        payment_qs.aggregate.return_value = {"total": 0}
        payment_qs.values.return_value.distinct.return_value.count.return_value = 0

        dashboard(request)

        payment_qs.filter.assert_called_once_with(order__shift_id=12)
