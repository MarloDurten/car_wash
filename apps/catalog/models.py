from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

PERCENT = [MinValueValidator(0), MaxValueValidator(100)]


class Box(models.Model):
    name = models.CharField("Бокс / пост", max_length=50, unique=True)

    class Meta:
        managed = False
        db_table = "boxes"
        verbose_name = "Пост"
        verbose_name_plural = "Посты"

    def __str__(self) -> str:
        return self.name


class Discount(models.Model):
    PAYROLL_GROSS = "gross"
    PAYROLL_NET = "net"
    PAYROLL_BASE_CHOICES = [
        (PAYROLL_GROSS, "От полной цены, до скидки"),
        (PAYROLL_NET, "От суммы после скидки"),
    ]

    name_of_discount = models.CharField("Название", max_length=50, blank=True)
    percentage = models.DecimalField(
        "Процент",
        max_digits=5,
        decimal_places=2,
        validators=PERCENT,
        null=True,
        blank=True,
    )
    payroll_base = models.CharField(
        "Доли сотрудников считаются",
        max_length=10,
        choices=PAYROLL_BASE_CHOICES,
        default=PAYROLL_GROSS,
        help_text="От суммы после скидки — скидка уменьшает и заработок менеджера и мойщиков в этом заказе.",
    )
    type_of_discount = models.CharField(
        "Нужна ли причина",
        max_length=30,
        blank=True,
        help_text="Если нужна, менеджер не сможет дать скидку, не написав почему.",
    )

    class Meta:
        managed = False
        db_table = "discounts"
        verbose_name = "Скидка"
        verbose_name_plural = "Скидки"

    def __str__(self) -> str:
        return self.name_of_discount or f"Скидка #{self.pk}"


class Service(models.Model):
    CAR_CLASSES = [(n, f"{n} класс") for n in range(1, 6)]

    name = models.CharField("Услуга", max_length=120)
    type_of_service = models.CharField("Группа", max_length=30)
    car_class = models.PositiveSmallIntegerField(
        "Класс машины",
        choices=CAR_CLASSES,
        null=True,
        blank=True,
        help_text="Пусто — услуга для любого класса.",
    )
    price_is_minimum = models.BooleanField(
        "Цена «от»",
        default=False,
        help_text="Цена в прайсе — минимальная. Итоговую менеджер вписывает в заказе.",
    )
    price = models.DecimalField("Цена", max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    manager_cut = models.DecimalField("Доля менеджера, %", max_digits=5, decimal_places=2, validators=PERCENT)
    washer_cut = models.DecimalField("Доля мойщика, %", max_digits=5, decimal_places=2, validators=PERCENT)

    class Meta:
        managed = False
        db_table = "services"
        verbose_name = "Услуга"
        verbose_name_plural = "Услуги"

    def __str__(self) -> str:
        if self.car_class:
            return f"{self.name} ({self.car_class} класс)"
        return self.name
