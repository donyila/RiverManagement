"""مدل‌های شش بخش اطلاعاتی سامانه و فایل‌های پیوست."""
import os
import uuid
from datetime import date
from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.constants import JUDICIAL_OTHER_LABEL, JUDICIAL_STATUS_LABELS
from apps.core.jalali import jalali_str, to_persian_digits


class SectionRecord(models.Model):
    """فیلدهای مشترک همه بخش‌ها همراه با مشخصات سیستمی."""

    SECTION_KEY: str = ""

    river = models.CharField("رودخانه", max_length=120, db_index=True)
    date = models.DateField("تاریخ", db_index=True)
    region = models.CharField("منطقه – روستا", max_length=200, blank=True, db_index=True)
    archive_no = models.CharField("بایگانی", max_length=100, blank=True, db_index=True)
    created_at = models.DateTimeField("تاریخ و ساعت ایجاد", auto_now_add=True)
    updated_at = models.DateTimeField("آخرین ویرایش", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر ایجادکننده",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر آخرین ویرایش‌کننده",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    attachments = GenericRelation(
        "records.Attachment",
        related_query_name="%(class)s_attachments",
        verbose_name="فایل‌های پیوست",
    )

    class Meta:
        abstract = True
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.title_for_record()} - {self.river} - {jalali_str(self.date)}"

    @property
    def section_key(self) -> str:
        return self.SECTION_KEY

    def title_for_record(self) -> str:
        from .registry import SECTIONS

        return SECTIONS.get(self.SECTION_KEY, {}).get("singular", self._meta.verbose_name)

    def summary(self) -> str:
        return str(self)

    @property
    def attachment_list(self):
        return self.attachments.all()

    def section_url(self) -> str:
        return f"record_detail:{self.SECTION_KEY}"

    @property
    def persian_date(self) -> str:
        return jalali_str(self.date)


# اعتبارسنجی مشترک مساحت‌ها: مقدار منفی پذیرفته نمی‌شود
AREA_VALIDATORS = [MinValueValidator(Decimal("0"))]


def judicial_selected_statuses(raw: str) -> list[str]:
    """وضعیت‌های ذخیره‌شده و مرتب‌شده بر اساس اولویت ثابت فهرست."""
    values = [part.strip() for part in (raw or "").split(",") if part.strip()]
    return [label for label in JUDICIAL_STATUS_LABELS if label in values]


def utm_text(value, digits: int) -> str:
    """نمایش UTM به‌صورت عدد صحیح با تعداد ارقام ثابت و بدون جداکننده."""
    if value in (None, ""):
        return ""
    try:
        return f"{int(value):0{digits}d}"
    except (TypeError, ValueError):
        return str(value)


# --------------------------------------------------------------------- اخطاریه
class Announcement(SectionRecord):
    SECTION_KEY = "announcement"
    UTM_X_DIGITS = 6
    UTM_Y_DIGITS = 7
    violator_name = models.CharField("نام متخلف", max_length=200, db_index=True)
    utm_x = models.DecimalField("UTM-X", max_digits=14, decimal_places=4, null=True, blank=True)
    utm_y = models.DecimalField("UTM-Y", max_digits=14, decimal_places=4, null=True, blank=True)
    violation_type = models.CharField("نوع تخلف", max_length=150, db_index=True)
    issuer_name = models.CharField("صادر کننده اخطاریه", max_length=200, blank=True)

    class Meta(SectionRecord.Meta):
        verbose_name = "اخطاریه"
        verbose_name_plural = "اخطاریه‌ها"
        indexes = [models.Index(fields=["violation_type"]), models.Index(fields=["violator_name"])]

    @property
    def utm_x_display(self) -> str:
        return utm_text(self.utm_x, self.UTM_X_DIGITS)

    @property
    def utm_y_display(self) -> str:
        return utm_text(self.utm_y, self.UTM_Y_DIGITS)


# --------------------------------------------------------------------- بازدید
class Visit(SectionRecord):
    SECTION_KEY = "visit"
    visit_location = models.CharField("محل بازدید", max_length=255, blank=True)
    inspector_name = models.CharField("کارشناس بازدید کننده", max_length=200, blank=True, db_index=True)
    driver_name = models.CharField("راننده", max_length=200, blank=True)

    class Meta(SectionRecord.Meta):
        verbose_name = "بازدید"
        verbose_name_plural = "بازدیدها"


# ------------------------------------------------------------------- استعلام
class Inquiry(SectionRecord):
    SECTION_KEY = "inquiry"
    applicant_name = models.CharField("نام متقاضی", max_length=200, db_index=True)
    reference_authority = models.CharField("مرجع استعلام گیرنده", max_length=255, blank=True)
    samir_registered = models.BooleanField("ثبت سامیر", null=True, blank=True, db_index=True)
    registered_by = models.CharField("کاربر ثبت کننده", max_length=200, blank=True, db_index=True)

    class Meta(SectionRecord.Meta):
        verbose_name = "استعلام"
        verbose_name_plural = "استعلامات"

    @property
    def samir_label(self) -> str:
        if self.samir_registered is None:
            return "—"
        return "ثبت گردید" if self.samir_registered else "ثبت نگردید"


# ---------------------------------------------------------------------- ساماب
class Samab(SectionRecord):
    SECTION_KEY = "samab"
    applicant_name = models.CharField("نام متقاضی", max_length=200, db_index=True)
    subscription_no = models.BigIntegerField("شماره اشتراک", null=True, blank=True, db_index=True)
    opinion_no = models.CharField("شماره نظریه", max_length=100, blank=True)
    total_area = models.DecimalField(
        "مساحت کل",
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="هکتار",
        validators=AREA_VALIDATORS,
    )
    flood_plain_area = models.DecimalField(
        "واقع در بستر سیلابی",
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="هکتار",
        validators=AREA_VALIDATORS,
    )
    quantitative_buffer_area = models.DecimalField(
        "واقع در حریم کمی",
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="هکتار",
        validators=AREA_VALIDATORS,
    )
    qualitative_buffer_area = models.DecimalField(
        "واقع در حریم کیفی",
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="هکتار",
        validators=AREA_VALIDATORS,
    )
    outside_buffer_area = models.DecimalField(
        "خارج از بستر و حریم",
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="هکتار",
        validators=AREA_VALIDATORS,
    )
    registered_by = models.CharField("کاربر ثبت کننده", max_length=200, blank=True, db_index=True)

    class Meta(SectionRecord.Meta):
        verbose_name = "ساماب"
        verbose_name_plural = "ساماب"

    @property
    def subscription_no_display(self) -> str:
        """شماره اشتراک به‌صورت عدد صحیح و بدون جداکننده هزارگان."""
        if self.subscription_no is None:
            return ""
        return to_persian_digits(self.subscription_no)


# --------------------------------------------------------------- اقدامات قضایی
class Judicial(SectionRecord):
    SECTION_KEY = "judicial"
    violator_name = models.CharField("نام متخلف", max_length=200, db_index=True)
    violation_type = models.CharField("نوع تخلف", max_length=150, db_index=True)
    last_status = models.CharField("آخرین وضعیت", max_length=255, blank=True, db_index=True)
    statuses = models.CharField("وضعیت‌های انتخاب‌شده", max_length=500, blank=True)
    other_status = models.CharField("شرح سایر وضعیت‌ها", max_length=255, blank=True)

    class Meta(SectionRecord.Meta):
        verbose_name = "اقدام قضایی"
        verbose_name_plural = "اقدامات قضایی"

    @property
    def status_labels(self) -> list[str]:
        return judicial_selected_statuses(self.statuses)

    @property
    def status_summary(self) -> str:
        """همه وضعیت‌های انتخاب‌شده به ترتیب اولویت، همراه با شرح «سایر»."""
        labels = self.status_labels
        if not labels:
            return self.last_status or ""
        summary = "، ".join(labels)
        if JUDICIAL_OTHER_LABEL in labels and self.other_status:
            summary = f"{summary} — شرح: {self.other_status}"
        return summary


# ------------------------------------------------------------------- آزادسازی
class Release(SectionRecord):
    SECTION_KEY = "release"
    violator_name = models.CharField("نام متخلف", max_length=200, db_index=True)
    violation_type = models.CharField("نوع تخلف", max_length=150, db_index=True)
    released_area = models.DecimalField(
        "مساحت آزادسازی شده", max_digits=14, decimal_places=2, help_text="هکتار"
    )
    registered_by = models.CharField("کاربر ثبت کننده", max_length=200, blank=True, db_index=True)

    class Meta(SectionRecord.Meta):
        verbose_name = "آزادسازی"
        verbose_name_plural = "آزادسازی"

    @property
    def released_area_display(self) -> str:
        from apps.core.jalali import format_number

        return f"{format_number(self.released_area, 2)} هکتار"


# ---------------------------------------------------------------------- پیوست
def attachment_upload_to(instance, filename):
    section = instance.section_key or "general"
    extension = os.path.splitext(filename)[1].lower()
    safe_name = f"{uuid.uuid4().hex}{extension}"
    return f"attachments/{section}/{date.today():%Y/%m}/{safe_name}"


class Attachment(models.Model):
    """اطلاعات فایل پیوست در پایگاه داده و فایل در فضای ذخیره‌سازی سرور."""

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, verbose_name="نوع رکورد")
    object_id = models.PositiveIntegerField("شناسه رکورد")
    content_object = GenericForeignKey("content_type", "object_id")
    file = models.FileField("فایل", upload_to=attachment_upload_to, max_length=255)
    original_name = models.CharField("نام اصلی فایل", max_length=255)
    size = models.PositiveBigIntegerField("حجم فایل (بایت)", default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر بارگذاری‌کننده",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
    )
    uploaded_at = models.DateTimeField("تاریخ بارگذاری", auto_now_add=True)

    class Meta:
        verbose_name = "فایل پیوست"
        verbose_name_plural = "فایل‌های پیوست"
        ordering = ["uploaded_at", "id"]
        indexes = [models.Index(fields=["content_type", "object_id"])]

    def __str__(self):
        return self.original_name

    @property
    def section_key(self) -> str:
        if not self.content_type_id:
            return ""
        from .registry import SECTION_BY_MODEL

        return SECTION_BY_MODEL.get(self.content_type.model_class(), "")

    @property
    def size_display(self) -> str:
        size = float(self.size or 0)
        for unit in ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"]:
            if size < 1024 or unit == "گیگابایت":
                return f"{size:.0f} {unit}" if unit == "بایت" else f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} گیگابایت"
