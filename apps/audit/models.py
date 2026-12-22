from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """Строки пишутся триггерами PostgreSQL; таблица создаётся SQL (docker/init)."""

    id = models.AutoField(primary_key=True)
    table_name = models.CharField(max_length=50, blank=True)
    record_id = models.BigIntegerField(null=True, blank=True)
    action = models.CharField(max_length=10, blank=True)
    old_values = models.JSONField(null=True, blank=True)
    new_values = models.JSONField(null=True, blank=True)
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.DO_NOTHING,
        db_column="changed_by",
        related_name="+",
    )
    comment = models.TextField()
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        managed = False
        db_table = "audit_log"
        verbose_name = "Запись журнала"
        verbose_name_plural = "Журнал действий"
        ordering = ["-changed_at"]
