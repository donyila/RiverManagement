"""مدل کاربر سفارشی با نقش و سطوح دسترسی بخش‌ها."""
from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    """کاربر سامانه؛ نقش «مدیر سیستم» دسترسی کامل دارد و «کاربر عادی» محدود است."""

    class Role(models.TextChoices):
        MANAGER = "manager", "مدیر سیستم"
        USER = "user", "کاربر عادی"

    full_name = models.CharField("نام و نام خانوادگی", max_length=150, blank=True)
    role = models.CharField("نقش", max_length=20, choices=Role.choices, default=Role.USER)
    allowed_sections = models.JSONField("بخش‌های مجاز", default=list, blank=True)
    can_edit = models.BooleanField("اجازه ویرایش رکوردها", default=True)
    phone = models.CharField("تلفن تماس", max_length=20, blank=True)

    class Meta:
        verbose_name = "کاربر"
        verbose_name_plural = "کاربران"
        ordering = ["username"]

    def __str__(self):
        return self.full_name or self.username

    # ------------------------------------------------------------------ نقش
    @property
    def is_manager(self) -> bool:
        return self.role == self.Role.MANAGER or self.is_superuser

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    def has_full_access(self) -> bool:
        return self.is_manager

    # ------------------------------------------------------------- دسترسی‌ها
    def can_access(self, section_key: str) -> bool:
        if not self.is_authenticated:
            return False
        if self.is_manager:
            return True
        return section_key in (self.allowed_sections or [])

    def can_edit_section(self, section_key: str) -> bool:
        return self.can_access(section_key) and (self.is_manager or self.can_edit)

    def can_delete_section(self, section_key: str) -> bool:
        return self.can_access(section_key) and self.is_manager

    def accessible_sections(self) -> list[str]:
        from apps.records.registry import ALL_ACCESS_KEYS

        if self.is_manager:
            return list(ALL_ACCESS_KEYS)
        allowed = [key for key in ALL_ACCESS_KEYS if key in (self.allowed_sections or [])]
        return allowed
