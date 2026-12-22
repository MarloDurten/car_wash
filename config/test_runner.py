"""Тестовая база создаётся тем же SQL, что и рабочая: модели CRM не управляются миграциями."""

from django.core.management import call_command
from django.db.models.signals import pre_migrate
from django.test.runner import DiscoverRunner


def _create_crm_schema(**kwargs):
    from apps.accounts.management.commands.init_crm_db import apply_init_sql

    if kwargs.get("using") == "default":
        apply_init_sql()


class CrmTestRunner(DiscoverRunner):
    def setup_databases(self, **kwargs):
        pre_migrate.connect(_create_crm_schema, dispatch_uid="crm_test_schema")
        try:
            config = super().setup_databases(**kwargs)
        finally:
            pre_migrate.disconnect(dispatch_uid="crm_test_schema")
        if config:
            call_command("ensure_auth_m2m", verbosity=0)
            call_command("apply_crm_schema_upgrades", verbosity=0)
        return config
