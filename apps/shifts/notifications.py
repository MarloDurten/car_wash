"""Письмо владельцу после закрытия смены. Выключено, пока EMAIL_ENABLED=false."""

from __future__ import annotations

import logging
import threading

from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)


def email_problems() -> list[str]:
    """Чего не хватает в настройках, чтобы письма уходили."""
    problems = []
    if not settings.EMAIL_ENABLED:
        problems.append("EMAIL_ENABLED=false — почта выключена")
    if not settings.EMAIL_HOST:
        problems.append("не задан EMAIL_HOST (SMTP-сервер)")
    if not settings.DEFAULT_FROM_EMAIL:
        problems.append("не задан EMAIL_FROM или EMAIL_HOST_USER (отправитель)")
    if not settings.SHIFT_REPORT_RECIPIENTS:
        problems.append("не задан SHIFT_REPORT_RECIPIENTS (кому отправлять)")
    if settings.EMAIL_USE_SSL and settings.EMAIL_USE_TLS:
        problems.append("EMAIL_USE_SSL и EMAIL_USE_TLS нельзя включать вместе")
    return problems


def build_shift_report(shift_id: int) -> tuple[str, str]:
    from .models import WorkShift
    from .services import ShiftService

    shift = WorkShift.objects.select_related("opened_by", "closed_by").get(pk=shift_id)
    ctx = ShiftService.z_report_context(shift)
    subject = f"{settings.SITE_NAME}: смена №{shift.pk} закрыта, {shift.business_date:%d.%m.%Y}: выручка {ctx['expected_revenue']} ₽"
    lines = [
        f"Открыл: {shift.opened_by.username}. Закрыл: {shift.closed_by.username}.",
        f"Выручка: {ctx['expected_revenue']} ₽",
        f"Закрыто заказов: {ctx['closed_orders_count']}",
        "",
        *[f"{row['label']}: {row['revenue']} ₽" for row in ctx["payment_types"]],
        "",
        f"Должно быть в кассе: {ctx['expected_cash']} ₽",
        f"Посчитали: {ctx['actual_cash']} ₽",
        f"Расхождение: {ctx['variance']} ₽",
    ]
    if shift.close_comment:
        lines += ["", f"Комментарий: {shift.close_comment}"]
    return subject, "\n".join(lines)


def _deliver(subject: str, body: str) -> None:
    try:
        send_mail(subject, body, settings.DEFAULT_FROM_EMAIL, settings.SHIFT_REPORT_RECIPIENTS)
        logger.info("Итоги смены отправлены: %s", subject)
    except Exception:
        # Нет интернета или отказ SMTP не должны мешать работе точки.
        logger.exception("Итоги смены не отправлены: %s", subject)


def send_shift_report(shift_id: int) -> None:
    if not settings.EMAIL_ENABLED:
        return
    try:
        problems = email_problems()
        if problems:
            logger.error("Почта не настроена: %s", "; ".join(problems))
            return
        subject, body = build_shift_report(shift_id)
    except Exception:
        logger.exception("Не удалось подготовить итоги смены %s", shift_id)
        return
    # Отдельный поток: закрытие смены не ждёт почтовый сервер.
    threading.Thread(target=_deliver, args=(subject, body), daemon=True).start()
