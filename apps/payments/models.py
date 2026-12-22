from django.db import models

from apps.orders.models import Order


class Payment(models.Model):
    order = models.ForeignKey(
        Order,
        verbose_name="Заказ",
        null=True,
        blank=True,
        on_delete=models.CASCADE,
        db_column="order_id",
        related_name="payments",
    )
    amount = models.DecimalField("Сумма", max_digits=10, decimal_places=2)
    payment_type = models.CharField("Тип оплаты", max_length=20, blank=True)
    payment_method = models.CharField("Способ", max_length=50, blank=True)
    is_advance = models.BooleanField("Аванс", default=False)
    is_voided = models.BooleanField(
        "Аннулирован (не в выручке)",
        default=False,
        db_column="is_voided",
    )
    is_refund = models.BooleanField("Возврат", default=False, db_column="is_refund")
    reverses_payment = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT,
        db_column="reverses_payment_id", related_name="refunds",
    )
    paid_at = models.DateTimeField("Оплачено", auto_now_add=True, db_column="paid_at")

    class Meta:
        managed = False
        db_table = "payments"
        verbose_name = "Оплата"
        verbose_name_plural = "Оплаты"
        indexes = [
            models.Index(fields=["order_id"], name="idx_payments_order"),
        ]

    def __str__(self) -> str:
        return f"Платёж #{self.pk} — {self.amount}"

    @classmethod
    def for_revenue(cls):
        """Платежи, которые входят в кассовую выручку и отчёты."""
        return cls.objects.filter(is_advance=False, is_voided=False)
