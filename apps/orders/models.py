from django.conf import settings
from django.db import models

from apps.catalog.models import Box, Discount, Service
from apps.clients.models import Car, Client


class Order(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Ожидает"
        IN_PROGRESS = "in_progress", "В работе"
        READY_FOR_PAYMENT = "ready_for_payment", "Готов к оплате"
        CLOSED = "closed", "Закрыт"
        CANCELLED = "cancelled", "Отменён"
        REFUNDED = "refunded", "Деньги возвращены"

    # Заказ ещё в работе: его можно менять, отменить или оплатить.
    UNFINISHED_STATUSES = (Status.PENDING, Status.IN_PROGRESS, Status.READY_FOR_PAYMENT)

    client = models.ForeignKey(
        Client,
        verbose_name="Клиент",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="client_id",
        related_name="orders",
    )
    car = models.ForeignKey(
        Car,
        verbose_name="Авто",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="car_id",
        related_name="orders",
    )
    box = models.ForeignKey(
        Box,
        verbose_name="Пост",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="box_id",
        related_name="orders",
    )
    manager = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="Менеджер",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="manager_id",
        related_name="managed_orders",
    )
    discount = models.ForeignKey(
        Discount,
        verbose_name="Скидка",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="discount_id",
        related_name="orders",
    )
    status = models.CharField(
        "Статус",
        max_length=20,
        choices=Status.choices,
        default=Status.PENDING,
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True, db_column="created_at")
    updated_at = models.DateTimeField("Обновлён", auto_now=True, db_column="updated_at")
    comment = models.TextField("Комментарий", blank=True)
    photo_urls = models.JSONField("Фото (URL)", default=list)
    gross_subtotal_at_close = models.DecimalField(
        "Полная цена услуг",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="gross_subtotal_at_close",
    )
    washer_pool_at_close = models.DecimalField(
        "Доля мойщиков",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="washer_pool_at_close",
    )
    manager_pool_at_close = models.DecimalField(
        "Доля менеджера",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="manager_pool_at_close",
    )
    discount_amount_at_close = models.DecimalField(
        "Скидка",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="discount_amount_at_close",
    )
    total_at_close = models.DecimalField(
        "Итого к оплате",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="total_at_close",
    )
    shift = models.ForeignKey(
        "shifts.WorkShift",
        verbose_name="Смена",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        db_column="shift_id",
        related_name="orders",
    )

    services = models.ManyToManyField(
        Service,
        through="OrderService",
        related_name="orders",
    )
    washers = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        through="OrderWasher",
        related_name="washed_orders",
    )

    class Meta:
        managed = False
        db_table = "orders"
        verbose_name = "Заказ"
        verbose_name_plural = "Заказы"
        indexes = [
            models.Index(fields=["client_id"], name="idx_orders_client"),
            models.Index(fields=["status", "created_at"], name="idx_orders_status_created"),
        ]

    def __str__(self) -> str:
        return f"Заказ #{self.pk}"


class OrderService(models.Model):
    pk = models.CompositePrimaryKey("order", "service")
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        db_column="order_id",
        related_name="order_services",
    )
    service = models.ForeignKey(
        Service,
        on_delete=models.PROTECT,
        db_column="service_id",
        related_name="order_services",
    )
    quantity = models.PositiveIntegerField("Кол-во", default=1)
    line_subtotal = models.DecimalField(
        "Сумма строки на момент закрытия (прайс×кол-во)",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="line_subtotal",
    )
    unit_price_at_close = models.DecimalField(
        "Цена единицы при закрытии",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="unit_price_at_close",
    )
    unit_price = models.DecimalField(
        "Цена в этом заказе",
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        db_column="unit_price",
        help_text="Только для услуг с ценой «от». Пусто — цена из прайса.",
    )
    service_name_at_close = models.CharField(
        "Название услуги при закрытии",
        max_length=120,
        blank=True,
        default="",
        db_column="service_name_at_close",
    )

    class Meta:
        managed = False
        db_table = "order_services"
        verbose_name = "Услуга в заказе"
        verbose_name_plural = "Услуги в заказе"

    @property
    def price(self):
        """Цена единицы: вписанная в заказ для услуг «от», иначе из прайса."""
        from .pricing import line_unit_price

        return line_unit_price(self)


class OrderWasher(models.Model):
    pk = models.CompositePrimaryKey("order", "washer")
    order = models.ForeignKey(
        Order,
        on_delete=models.CASCADE,
        db_column="order_id",
        related_name="order_washers",
    )
    washer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.RESTRICT,
        db_column="washer_id",
        related_name="order_washer_links",
    )

    class Meta:
        managed = False
        db_table = "order_washers"
        verbose_name = "Мойщик на заказе"
        verbose_name_plural = "Мойщики на заказе"


class OrderPhotoMeta(models.Model):
    """Метаданные фото заказа (хранятся в отдельной БД photo_meta)."""

    photo_token = models.UUIDField(unique=True, db_column="photo_token")
    order_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    storage_key = models.CharField(max_length=255)
    public_url = models.TextField()
    plate_raw = models.CharField(max_length=32, blank=True, default="")
    plate_normalized = models.CharField(max_length=20, blank=True, default="")
    confidence = models.DecimalField(max_digits=5, decimal_places=4, null=True, blank=True)
    captured_at = models.DateTimeField(db_column="captured_at")
    created_by_id = models.BigIntegerField(null=True, blank=True)
    source = models.CharField(max_length=20, blank=True, default="manual")
    is_confirmed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True, db_column="created_at")
    updated_at = models.DateTimeField(auto_now=True, db_column="updated_at")

    class Meta:
        managed = False
        db_table = "order_photo_meta"
        verbose_name = "Метаданные фото заказа"
        verbose_name_plural = "Метаданные фото заказов"
