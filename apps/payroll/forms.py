from django import forms
from django.contrib.auth import get_user_model

from apps.accounts.rbac import is_owner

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

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.owner_mode = bool(user is None or is_owner(user))
        if not self.owner_mode:
            # Менеджер только выдаёт аванс по поручению владельца и не себе.
            self.fields["employee"].queryset = self.fields["employee"].queryset.exclude(pk=user.pk).exclude(is_superuser=True).exclude(role__name="owner")
            self.fields["payout_type"].choices = [(EmployeePayout.PayoutType.ADVANCE, "Аванс")]
            for name in ("paid_at", "accrual_period_start", "accrual_period_end", "build_accrual_lines"):
                del self.fields[name]
            self.fields["comment"].label = "Комментарий (по чьему поручению, наличными или переводом)"
