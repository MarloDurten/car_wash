from django import forms
from django.contrib import admin, messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect, render
from django.urls import path

from apps.orders.services import discount_requires_manager_reason

from .models import Box, Discount, Service
from .price_import import PriceImportError, import_price_list, parse_special_cuts


@admin.register(Box)
class BoxAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


class DiscountForm(forms.ModelForm):
    payroll_base = forms.ChoiceField(
        label="Доли сотрудников считаются",
        choices=Discount.PAYROLL_BASE_CHOICES,
        initial=Discount.PAYROLL_GROSS,
        widget=forms.RadioSelect,
        help_text=(
            "Пример: услуга 2 000 ₽, скидка 10%, доля мойщика 25%. "
            "От полной цены — мойщик получит 500 ₽, от суммы после скидки — 450 ₽."
        ),
    )
    type_of_discount = forms.ChoiceField(
        label="Нужна ли причина",
        required=False,
        choices=[("", "Нет, обычная скидка"), ("requires_reason", "Да, менеджер пишет причину")],
        help_text="Если нужна, менеджер не сможет дать скидку, не написав почему.",
    )

    class Meta:
        model = Discount
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # В старых записях тип вводили словами: показываем, к чему он относится.
        needs_reason = discount_requires_manager_reason(self.instance)
        self.initial["type_of_discount"] = "requires_reason" if needs_reason else ""


@admin.register(Discount)
class DiscountAdmin(admin.ModelAdmin):
    list_display = ("name_of_discount", "percentage", "payroll_base", "needs_reason")
    search_fields = ("name_of_discount",)
    form = DiscountForm

    @admin.display(description="Нужна причина", boolean=True)
    def needs_reason(self, obj):
        return discount_requires_manager_reason(obj)


class PriceImportForm(forms.Form):
    file = forms.FileField(label="Файл прайса (.xls)")
    manager_cut = forms.DecimalField(label="Доля менеджера, %", initial=10, min_value=0, max_value=100, decimal_places=2)
    washer_cut = forms.DecimalField(label="Доля мойщика, %", initial=25, min_value=0, max_value=100, decimal_places=2)
    special = forms.CharField(
        label="Особые доли",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Предпродажная подготовка: 10/30"}),
        help_text="По строке на услугу: начало названия, двоеточие, доля менеджера / доля мойщика.",
    )
    update_cuts = forms.BooleanField(
        label="Поменять доли и у уже заведённых услуг",
        required=False,
        help_text="Без галочки доли ставятся только новым услугам, у остальных меняется лишь цена.",
    )


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "car_class", "price", "price_is_minimum", "manager_cut", "washer_cut", "type_of_service")
    list_display_links = ("name",)
    list_editable = ("price", "manager_cut", "washer_cut")
    list_filter = ("car_class", "type_of_service", "price_is_minimum")
    search_fields = ("name",)
    ordering = ("id",)
    list_per_page = 300
    empty_value_display = "любой"
    change_list_template = "admin/catalog/service/change_list.html"

    def get_urls(self):
        urls = [
            path(
                "import/",
                self.admin_site.admin_view(self.import_view),
                name="catalog_service_import",
            ),
        ]
        return urls + super().get_urls()

    def import_view(self, request):
        if not self.has_change_permission(request) or not self.has_add_permission(request):
            raise PermissionDenied
        form = PriceImportForm(request.POST or None, request.FILES or None)
        if request.method == "POST" and form.is_valid():
            cd = form.cleaned_data
            try:
                result = import_price_list(
                    cd["file"].read(),
                    manager_cut=cd["manager_cut"],
                    washer_cut=cd["washer_cut"],
                    special=parse_special_cuts(cd["special"]),
                    update_cuts=cd["update_cuts"],
                )
            except PriceImportError as exc:
                form.add_error(None, str(exc))
            else:
                messages.success(
                    request,
                    f"Прайс загружен (лист: {', '.join(result.sheets)}). Добавлено услуг: {result.created}, "
                    f"цены изменены: {result.updated}, без изменений: {result.unchanged}.",
                )
                return redirect("admin:catalog_service_changelist")
        context = {
            **self.admin_site.each_context(request),
            "opts": self.model._meta,
            "form": form,
            "title": "Загрузить прайс из Excel",
        }
        return render(request, "admin/catalog/service/import.html", context)

