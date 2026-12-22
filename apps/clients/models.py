from django.db import models

from apps.catalog.models import PERCENT


class Client(models.Model):
    full_name = models.CharField("ФИО / название", max_length=255)
    phone = models.CharField("Телефон", max_length=20, blank=True)
    client_type = models.CharField(
        "Тип клиента",
        max_length=20,
        choices=[("physical", "Частное лицо"), ("legal", "Организация")],
        default="physical",
    )
    permanent_discount = models.DecimalField(
        "Постоянная скидка, %",
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=PERCENT,
    )
    created_at = models.DateTimeField("Создан", auto_now_add=True, db_column="created_at")

    class Meta:
        managed = False
        db_table = "clients"
        verbose_name = "Клиент"
        verbose_name_plural = "Клиенты"

    def __str__(self) -> str:
        return self.full_name


class Car(models.Model):
    owner = models.ForeignKey(
        Client,
        verbose_name="Владелец",
        on_delete=models.CASCADE,
        db_column="owner_id",
        related_name="cars",
    )
    license_plate = models.CharField("Госномер", max_length=20, unique=True)
    model = models.CharField("Модель", max_length=100, blank=True)
    category = models.CharField("Категория", max_length=50, blank=True)

    class Meta:
        managed = False
        db_table = "cars"
        verbose_name = "Автомобиль"
        verbose_name_plural = "Автомобили"
        indexes = [
            models.Index(fields=["owner_id"], name="idx_cars_owner"),
        ]

    def __str__(self) -> str:
        return self.license_plate
