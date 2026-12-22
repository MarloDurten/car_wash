import re
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError

from apps.accounts.rbac import ROLE_WASHER
from apps.accounts.templatetags.ui import money
from apps.catalog.models import Box, Discount, Service
from apps.clients.models import Car, Client
from .validators import normalize_phone_ru, normalize_plate_ru

User = get_user_model()


CAR_CLASS_CHOICES = [(str(n), f"{n} класс") for n in range(1, 6)]
CAR_CLASS_LABEL = re.compile(r"^\s*([1-5])\s*класс", re.IGNORECASE)
MAX_LINE_PRICE = Decimal("9999999")


def car_class_from_category(category: str) -> int | None:
    """«2 класс» в поле класса машины → 2. Иначе None."""
    match = CAR_CLASS_LABEL.match(category or "")
    return int(match.group(1)) if match else None


class ServiceCheckboxes(forms.CheckboxSelectMultiple):
    """Галочки услуг с приметами для страницы: класс машины и минимальная цена «от»."""

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(name, value, label, selected, index, subindex, attrs)
        service = getattr(value, "instance", None)
        if service is not None:
            option["attrs"]["data-class"] = str(service.car_class or "")
            if service.price_is_minimum:
                option["attrs"]["data-min"] = "1"
        return option


class ServiceChoiceField(forms.ModelMultipleChoiceField):
    """Услуги галочками и с ценой: в списке с Ctrl лёгкий клик сбрасывает весь выбор."""

    widget = ServiceCheckboxes

    def label_from_instance(self, obj):
        if obj.price_is_minimum:
            return f"{obj.name} — от {money(obj.price)}"
        return f"{obj.name} — {money(obj.price)}"


def services_queryset():
    # Порядок как в прайсе: услуги заводятся загрузкой прайса по строкам.
    return Service.objects.all().order_by("id")


class ServicePricingMixin:
    """Класс машины и цены услуг «от»: общая проверка для нового и изменяемого заказа."""

    def clean_services_pricing(self, cleaned):
        services = list(cleaned.get("services") or [])
        chosen = int(cleaned["car_class"]) if cleaned.get("car_class") else None
        classes = {s.car_class for s in services if s.car_class}
        if len(classes) > 1:
            raise ValidationError("Отмечены услуги для разных классов машины. Оставьте услуги одного класса.")
        if classes:
            only = next(iter(classes))
            if chosen and chosen != only:
                raise ValidationError(
                    f"Выбран {chosen} класс, а услуги отмечены для {only} класса. Проверьте класс машины."
                )
            chosen = only
        cleaned["car_class_resolved"] = chosen

        prices = {}
        for service in services:
            if not service.price_is_minimum:
                continue
            raw = str(self.data.get(f"price_{service.pk}") or "")
            raw = raw.replace(" ", "").replace("\u00a0", "").replace("₽", "").replace(",", ".")
            if not raw:
                raise ValidationError(f"Впишите цену для «{service.name}»: от {money(service.price)}.")
            try:
                value = Decimal(raw)
            except InvalidOperation:
                raise ValidationError(f"Цена для «{service.name}» должна быть числом.") from None
            if not value.is_finite() or value > MAX_LINE_PRICE:
                raise ValidationError(f"Проверьте цену для «{service.name}».")
            if value < service.price:
                raise ValidationError(f"Цена для «{service.name}» не может быть меньше {money(service.price)}.")
            prices[service.pk] = value.quantize(Decimal("0.01"))
        cleaned["custom_prices"] = prices
        return cleaned


class DiscountChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        label = obj.name_of_discount or f"Скидка №{obj.pk}"
        if obj.percentage is not None:
            label += f" — {obj.percentage.normalize():f}%"
        if obj.payroll_base == Discount.PAYROLL_NET:
            label += ", уменьшает доли сотрудников"
        return label


class CarChoiceField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        parts = [obj.license_plate, obj.model, obj.owner.full_name]
        return " · ".join(p for p in parts if p)


class OrderCreateForm(ServicePricingMixin, forms.Form):
    """Создание заказа: существующий клиент из базы или быстрый ввод нового у поста."""

    CLIENT_EXISTING = "existing"
    CLIENT_NEW = "new"

    PHONE_MODE_RU = "phone_ru"
    PHONE_MODE_COMMENT = "phone_comment"
    PLATE_MODE_RU = "plate_ru"
    PLATE_MODE_COMMENT = "plate_comment"

    client_mode = forms.ChoiceField(
        label="Клиент",
        choices=[
            (CLIENT_EXISTING, "Уже был у нас"),
            (CLIENT_NEW, "Новый клиент"),
        ],
        initial=CLIENT_EXISTING,
        widget=forms.RadioSelect,
    )
    client = forms.ModelChoiceField(
        queryset=Client.objects.all().order_by("full_name"),
        required=False,
        label="Клиент",
    )
    car = CarChoiceField(
        queryset=Car.objects.select_related("owner").order_by("license_plate"),
        required=False,
        label="Автомобиль",
    )
    new_client_name = forms.CharField(
        max_length=255,
        required=False,
        label="Имя клиента или организация",
        widget=forms.TextInput(attrs={"placeholder": "Например, Анна"}),
    )
    phone_entry_mode = forms.ChoiceField(
        label="Телефон",
        choices=[
            (PHONE_MODE_RU, "Российский номер"),
            (
                PHONE_MODE_COMMENT,
                "Другой номер — напишу в комментарии",
            ),
        ],
        initial=PHONE_MODE_RU,
        required=False,
        widget=forms.RadioSelect,
    )
    new_client_phone = forms.CharField(
        max_length=20,
        required=False,
        label="Номер телефона (можно не указывать)",
        widget=forms.TextInput(
            attrs={"placeholder": "Например +7 900 123-45-67 или 89001234567"}
        ),
    )
    plate_entry_mode = forms.ChoiceField(
        label="Госномер",
        choices=[
            (PLATE_MODE_RU, "Российский номер"),
            (
                PLATE_MODE_COMMENT,
                "Другой номер — напишу в комментарии",
            ),
        ],
        initial=PLATE_MODE_RU,
        required=False,
        widget=forms.RadioSelect,
    )
    new_car_plate = forms.CharField(
        max_length=20,
        required=False,
        label="Номер машины",
        widget=forms.TextInput(attrs={"placeholder": "Например А123ВС77"}),
    )
    new_car_model = forms.CharField(
        max_length=100,
        required=False,
        label="Марка и модель",
        widget=forms.TextInput(attrs={"placeholder": "Необязательно"}),
    )
    new_car_category = forms.CharField(
        max_length=50,
        required=False,
        label="Класс авто",
        widget=forms.TextInput(attrs={"placeholder": "Например, седан или кроссовер"}),
    )
    car_model_override = forms.CharField(
        max_length=100,
        required=False,
        label="Марка и модель (если нужно исправить)",
        widget=forms.TextInput(attrs={"placeholder": "Оставьте пустым, если всё верно"}),
    )
    car_category_override = forms.CharField(
        max_length=50,
        required=False,
        label="Класс авто (если нужно исправить)",
        widget=forms.TextInput(attrs={"placeholder": "Оставьте пустым, если всё верно"}),
    )
    photo_token = forms.CharField(required=False, widget=forms.HiddenInput)
    capture_source = forms.CharField(required=False, widget=forms.HiddenInput, initial="manual")
    box = forms.ModelChoiceField(
        queryset=Box.objects.all(),
        required=False,
        label="Пост",
    )
    discount = DiscountChoiceField(
        queryset=Discount.objects.all(),
        required=False,
        label="Скидка",
    )
    comment = forms.CharField(
        label="Комментарий к заказу",
        required=False,
        widget=forms.Textarea(
            attrs={
                "rows": 4,
                "placeholder": "Пожелания клиента, иностранный номер, особенности машины",
            }
        ),
    )
    car_class = forms.ChoiceField(
        label="Класс машины",
        choices=CAR_CLASS_CHOICES,
        required=False,
        widget=forms.RadioSelect,
    )
    services = ServiceChoiceField(
        queryset=services_queryset(),
        label="Услуги",
    )
    washers = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(is_active=True, role__name=ROLE_WASHER).order_by("username"),
        required=False,
        label="Мойщики",
        widget=forms.CheckboxSelectMultiple,
    )

    def clean(self):
        cleaned = super().clean()
        mode = cleaned.get("client_mode")
        client = cleaned.get("client")
        car = cleaned.get("car")
        name = (cleaned.get("new_client_name") or "").strip()
        comment_text = (cleaned.get("comment") or "").strip()

        if mode == self.CLIENT_EXISTING:
            if not client:
                raise ValidationError("Выберите клиента.")
            if not car:
                raise ValidationError("Выберите автомобиль.")
            if car.owner_id != client.id:
                raise ValidationError("Выберите автомобиль, принадлежащий этому клиенту.")
            cleaned["car_model_override"] = (cleaned.get("car_model_override") or "").strip()
            cleaned["car_category_override"] = (cleaned.get("car_category_override") or "").strip()
        elif mode == self.CLIENT_NEW:
            if not name:
                raise ValidationError("Укажите имя или название нового клиента.")

            pmode = cleaned.get("phone_entry_mode") or self.PHONE_MODE_RU
            lmode = cleaned.get("plate_entry_mode") or self.PLATE_MODE_RU
            cleaned["phone_entry_mode"] = pmode
            cleaned["plate_entry_mode"] = lmode
            need_comment = pmode == self.PHONE_MODE_COMMENT or lmode == self.PLATE_MODE_COMMENT
            if need_comment and len(comment_text) < 5:
                raise ValidationError(
                    "Вы выбрали «Другой номер». Напишите его "
                    "в комментарии к заказу."
                )

            if pmode == self.PHONE_MODE_RU:
                raw_phone = (cleaned.get("new_client_phone") or "").strip()
                if raw_phone:
                    try:
                        cleaned["new_client_phone_resolved"] = normalize_phone_ru(raw_phone)
                    except ValidationError as e:
                        raise ValidationError(list(e.messages)) from e
                else:
                    cleaned["new_client_phone_resolved"] = ""
            else:
                cleaned["new_client_phone_resolved"] = ""

            if lmode == self.PLATE_MODE_RU:
                raw_plate = (cleaned.get("new_car_plate") or "").strip()
                if not raw_plate:
                    raise ValidationError(
                        "Укажите номер машины или выберите «Другой номер»."
                    )
                try:
                    plate_norm = normalize_plate_ru(raw_plate)
                except ValidationError as e:
                    raise ValidationError(list(e.messages)) from e
                if Car.objects.filter(license_plate=plate_norm).exists():
                    raise ValidationError(
                        "Эта машина уже была у нас. Выберите «Уже был у нас» "
                        "или проверьте номер."
                    )
                cleaned["new_car_plate_resolved"] = plate_norm
            else:
                cleaned["new_car_plate_resolved"] = None
            cleaned["new_car_model"] = (cleaned.get("new_car_model") or "").strip()
            cleaned["new_car_category"] = (cleaned.get("new_car_category") or "").strip()
        else:
            raise ValidationError("Выберите, новый клиент или уже был.")

        source = (cleaned.get("capture_source") or "manual").strip().lower()
        cleaned["capture_source"] = source if source in {"manual", "anpr"} else "manual"

        return self.clean_services_pricing(cleaned)


class OrderEditorForm(ServicePricingMixin, forms.Form):
    client = forms.ModelChoiceField(queryset=Client.objects.all(), label="Клиент")
    car = CarChoiceField(
        queryset=Car.objects.select_related("owner").order_by("license_plate"),
        label="Автомобиль",
    )
    box = forms.ModelChoiceField(
        queryset=Box.objects.all(),
        required=False,
        label="Пост",
    )
    discount = DiscountChoiceField(
        queryset=Discount.objects.all(),
        required=False,
        label="Скидка",
    )
    comment = forms.CharField(
        label="Комментарий",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    car_class = forms.ChoiceField(
        label="Класс машины",
        choices=CAR_CLASS_CHOICES,
        required=False,
        widget=forms.RadioSelect,
    )
    services = ServiceChoiceField(
        queryset=services_queryset(),
        label="Услуги",
    )
    washers = forms.ModelMultipleChoiceField(
        queryset=User.objects.filter(role__name=ROLE_WASHER).order_by("username"),
        required=False,
        label="Мойщики",
        widget=forms.CheckboxSelectMultiple,
    )
    updated_at = forms.DateTimeField(required=False, widget=forms.HiddenInput)

    def clean(self):
        cleaned = super().clean()
        client = cleaned.get("client")
        car = cleaned.get("car")
        if client and car and car.owner_id != client.id:
            raise ValidationError("Выберите автомобиль, принадлежащий этому клиенту.")
        return self.clean_services_pricing(cleaned)

    def apply_to_initial(self, order):
        self.fields["client"].initial = order.client_id
        self.fields["car"].initial = order.car_id
        self.fields["box"].initial = order.box_id
        self.fields["discount"].initial = order.discount_id
        self.fields["comment"].initial = order.comment
        self.fields["services"].initial = order.services.values_list("pk", flat=True)
        own_class = next((s.car_class for s in order.services.all() if s.car_class), None)
        if own_class is None and order.car_id:
            own_class = car_class_from_category(order.car.category)
        if own_class:
            self.fields["car_class"].initial = str(own_class)
        self.fields["washers"].initial = order.washers.values_list("pk", flat=True)
        self.fields["updated_at"].initial = order.updated_at


class DelayReasonForm(forms.Form):
    REASON_CHOICES = [
        ("queue", "Очередь / высокая загрузка"),
        ("client_late", "Клиент задерживается"),
        ("technical", "Техническая причина"),
        ("staff", "Нехватка персонала"),
        ("other", "Другое"),
    ]

    reason_code = forms.ChoiceField(label="Причина", choices=REASON_CHOICES)
    note = forms.CharField(
        label="Комментарий",
        max_length=300,
        widget=forms.Textarea(attrs={"rows": 2}),
    )


class CancelOrderForm(forms.Form):
    reason = forms.CharField(label="Почему отменяем", min_length=3, max_length=300, widget=forms.Textarea(attrs={"rows": 2}))
