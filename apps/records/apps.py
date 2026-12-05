"""برنامه ثبت و مدیریت سوابق شش‌گانه."""
from django.apps import AppConfig


class RecordsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.records"
    verbose_name = "سوابق حریم‌بانی"
