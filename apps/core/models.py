"""مدل‌های مشترک سامانه: گزارش رویدادها (Audit Log)."""
from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    """تاریخچه عملیات مهم سامانه شامل کاربر، زمان و نوع تغییر."""

    class Action(models.TextChoices):
        CREATE = "create", "ایجاد"
        UPDATE = "update", "ویرایش"
        DELETE = "delete", "حذف"
        LOGIN = "login", "ورود"
        LOGOUT = "logout", "خروج"
        BACKUP = "backup", "پشتیبان‌گیری"
        RESTORE = "restore", "بازیابی"
        EXPORT = "export", "خروجی گزارش"
        ATTACHMENT = "attachment", "فایل پیوست"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="audit_logs",
    )
    action = models.CharField("نوع عملیات", max_length=20, choices=Action.choices)
    section = models.CharField("بخش", max_length=50, blank=True)
    object_id = models.CharField("شناسه رکورد", max_length=50, blank=True)
    object_repr = models.CharField("شرح رکورد", max_length=255, blank=True)
    description = models.TextField("توضیحات", blank=True)
    ip_address = models.GenericIPAddressField("نشانی IP", null=True, blank=True)
    created_at = models.DateTimeField("تاریخ و ساعت", auto_now_add=True)

    class Meta:
        verbose_name = "رویداد سامانه"
        verbose_name_plural = "تاریخچه رویدادها"
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["section", "action"]), models.Index(fields=["-created_at"])]

    def __str__(self):
        return f"{self.get_action_display()} - {self.object_repr or self.section}"


def log_action(request, action, *, section="", obj=None, description="", object_id="", object_repr=""):
    """ثبت یک رویداد در تاریخچه سامانه."""
    user = getattr(request, "user", None)
    if user is not None and not getattr(user, "is_authenticated", False):
        user = None
    if obj is not None:
        object_id = object_id or str(getattr(obj, "pk", ""))
        object_repr = object_repr or str(obj)[:255]
    ip = None
    if request is not None:
        ip = request.META.get("HTTP_X_FORWARDED_FOR", "").split(",")[0].strip() or request.META.get(
            "REMOTE_ADDR"
        )
    return AuditLog.objects.create(
        user=user,
        action=action,
        section=section or "",
        object_id=str(object_id or ""),
        object_repr=(object_repr or "")[:255],
        description=description,
        ip_address=ip or None,
    )
