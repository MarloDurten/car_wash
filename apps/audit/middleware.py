from django.db import connection


class PostgreSQLAuditUserMiddleware:
    """
    Передаёт id пользователя приложения в сессию PostgreSQL (GUC app.current_user_id),
    чтобы триггер audit_trigger_func записывал корректный changed_by.
    """

    setting_name = "app.current_user_id"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if connection.vendor == "postgresql":
            uid = str(request.user.pk) if request.user.is_authenticated else ""
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config(%s, %s, false)", [self.setting_name, uid])

        try:
            return self.get_response(request)
        finally:
            if connection.vendor == "postgresql":
                with connection.cursor() as cursor:
                    cursor.execute(
                        "SELECT set_config(%s, %s, false)", [self.setting_name, ""]
                    )
