"""برنامه ثبت و مدیریت سوابق شش‌گانه، تصاویر و اشخاص."""
from django.apps import AppConfig


class RecordsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.records"
    verbose_name = "سوابق حریم‌بانی"

    def ready(self):
        from . import signals  # noqa: F401
