class ReadOnlyAdminMixin:
    """
    Деньги и заказы в админке — только просмотр: правка здесь обходит проверки
    смены, суммы и прав. Все изменения делаются на страницах CRM.
    """

    def has_module_permission(self, request):
        # На главной «Настроек» таких разделов нет: те же данные есть в самой программе.
        return False

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
