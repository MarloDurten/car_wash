from django import forms
from django.contrib.auth import get_user_model

from .models import EmployeePayout


class EmployeePayoutForm(forms.Form):
    employee = forms.ModelChoiceField(
        label="Сотрудник",
        queryset=get_user_model().objects.filter(is_active=True).order_by("username"),
    )
    payout_type = forms.ChoiceField(
        label="Что выдаём",
        choices=EmployeePayout.PayoutType.choices,
        initial=EmployeePayout.PayoutType.ADVANCE,
    )
    amount = forms.DecimalField(label="Сумма, ₽", max_digits=12, decimal_places=2, min_value=0.01)
    paid_at = forms.DateTimeField(
        label="Когда выдали (пусто — сейчас)",
        required=False,
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}),
    )
    accrual_period_start = forms.DateField(
        label="За период с",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    accrual_period_end = forms.DateField(
        label="по",
        required=False,
        widget=forms.DateInput(attrs={"type": "date"}),
    )
    build_accrual_lines = forms.BooleanField(
        label="Выдаём всё заработанное за период: отметить заказы как оплаченные",
        required=False,
        initial=False,
    )
    comment = forms.CharField(label="Комментарий", required=False, widget=forms.Textarea(attrs={"rows": 2}))
