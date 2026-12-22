from decimal import Decimal

from django import forms

from apps.accounts.models import User
from apps.accounts.rbac import ROLE_MANAGER, ROLE_OWNER, ROLE_WASHER

from .models import WorkShift


class OpenShiftForm(forms.Form):
    manager_present = forms.BooleanField(
        label="Я сегодня работаю",
        required=False,
        initial=True,
    )
    washers = forms.ModelMultipleChoiceField(
        label="Кто из мойщиков работает",
        queryset=User.objects.filter(is_active=True, role__name=ROLE_WASHER).order_by(
            "username"
        ),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )


class CloseShiftForm(forms.Form):
    actual_cash = forms.DecimalField(
        label="Сколько денег в кассе на самом деле, ₽",
        min_value=Decimal("0"),
        max_digits=12,
        decimal_places=2,
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class CashOperationForm(forms.Form):
    operation_type = forms.ChoiceField(label="Что сделали", choices=WorkShift._meta.apps.get_model("shifts", "CashOperation").Type.choices)
    amount = forms.DecimalField(label="Сумма, ₽", min_value=Decimal("0.01"), max_digits=12, decimal_places=2)
    comment = forms.CharField(label="Комментарий", min_length=3, max_length=300, widget=forms.Textarea(attrs={"rows": 2}))


class AddAttendanceForm(forms.Form):
    """Добавить сотрудника в состав уже открытой смены."""

    employee = forms.ModelChoiceField(label="Сотрудник", queryset=User.objects.none())

    def __init__(self, *args, shift, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["employee"].queryset = (
            User.objects.filter(
                is_active=True,
                role__name__in=(ROLE_OWNER, ROLE_MANAGER, ROLE_WASHER),
            )
            .exclude(shift_attendance_records__shift_id=shift.pk)
            .order_by("username")
        )


class ForceCloseShiftForm(forms.Form):
    """Принудительное закрытие открытой смены (owner)."""

    comment = forms.CharField(
        label="Причина принудительного закрытия",
        widget=forms.Textarea(attrs={"rows": 3}),
        min_length=5,
    )
