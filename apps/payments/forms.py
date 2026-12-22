from django import forms


class CloseOrderPaymentForm(forms.Form):
    """Сверка суммы с заказом — в PaymentWorkflowService под блокировкой (без дубля в clean_*)."""

    PAYMENT_TYPE_CHOICES = [
        ("cash", "Наличные"),
        ("card", "Карта"),
        ("transfer", "Перевод"),
        ("other", "Другое"),
    ]

    amount = forms.DecimalField(
        label="Сумма, ₽",
        max_digits=10,
        decimal_places=2,
        min_value=0.01,
    )
    payment_type = forms.ChoiceField(
        label="Как заплатили",
        choices=PAYMENT_TYPE_CHOICES,
        initial="cash",
    )
    payment_method = forms.CharField(
        label="Комментарий",
        max_length=50,
        required=False,
    )

    def __init__(self, *args, order=None, **kwargs):
        self.order = order
        super().__init__(*args, **kwargs)


class ReopenOrderForm(forms.Form):
    reason = forms.CharField(
        label="Что исправить",
        max_length=300,
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class RefundOrderForm(forms.Form):
    reason = forms.CharField(label="Почему возвращаем деньги", min_length=3, max_length=300, widget=forms.Textarea(attrs={"rows": 2}))
