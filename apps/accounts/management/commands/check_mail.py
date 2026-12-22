"""Проверка почты: показывает, чего не хватает, и отправляет пробное письмо."""

from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand, CommandError

from apps.shifts.notifications import email_problems


class Command(BaseCommand):
    help = "Проверяет настройки почты и отправляет пробное письмо получателям итогов смены."

    def handle(self, *args, **options):
        problems = email_problems()
        if problems:
            raise CommandError("Почта не готова:\n- " + "\n- ".join(problems))
        try:
            send_mail(
                f"{settings.SITE_NAME}: пробное письмо",
                "Почта настроена. Сюда будут приходить итоги смен.",
                settings.DEFAULT_FROM_EMAIL,
                settings.SHIFT_REPORT_RECIPIENTS,
            )
        except Exception as exc:
            raise CommandError(f"Письмо не отправлено: {exc}") from exc
        self.stdout.write(
            self.style.SUCCESS("Отправлено: " + ", ".join(settings.SHIFT_REPORT_RECIPIENTS))
        )
