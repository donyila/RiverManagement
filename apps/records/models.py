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
    # نام فیلد شخص در مدل‌های دارای شخص (اخطاریه، استعلام، ساماب، قضایی، آزادسازی)
    person_field: str | None = None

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

    def save(self, *args, **kwargs):
        """اتصال خودکار رکورد به شخص مرکزی بر اساس نام ثبت‌شده."""
        if self.person_field:
            from .persons import link_record_person

            link_record_person(self)
        super().save(*args, **kwargs)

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
    person_field = "violator_name"
    UTM_X_DIGITS = 6
    UTM_Y_DIGITS = 7
    violator_name = models.CharField("نام متخلف", max_length=200, db_index=True)
    utm_x = models.DecimalField("UTM-X", max_digits=14, decimal_places=4, null=True, blank=True)
    utm_y = models.DecimalField("UTM-Y", max_digits=14, decimal_places=4, null=True, blank=True)
    violation_type = models.CharField("نوع تخلف", max_length=150, db_index=True)
    issuer_name = models.CharField("صادر کننده اخطاریه", max_length=200, blank=True)
    person = models.ForeignKey(
        "records.Person",
        verbose_name="شخص",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_index=True,
        related_name="announcements",
    )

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
    person_field = "applicant_name"
    applicant_name = models.CharField("نام متقاضی", max_length=200, db_index=True)
    reference_authority = models.CharField("مرجع استعلام گیرنده", max_length=255, blank=True)
    samir_registered = models.BooleanField("ثبت سامیر", null=True, blank=True, db_index=True)
    registered_by = models.CharField("کاربر ثبت کننده", max_length=200, blank=True, db_index=True)
    person = models.ForeignKey(
        "records.Person",
        verbose_name="شخص",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_index=True,
        related_name="inquiries",
    )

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
    person_field = "applicant_name"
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
    person = models.ForeignKey(
        "records.Person",
        verbose_name="شخص",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_index=True,
        related_name="samabs",
    )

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
    person_field = "violator_name"
    violator_name = models.CharField("نام متخلف", max_length=200, db_index=True)
    violation_type = models.CharField("نوع تخلف", max_length=150, db_index=True)
    last_status = models.CharField("آخرین وضعیت", max_length=255, blank=True, db_index=True)
    statuses = models.CharField("وضعیت‌های انتخاب‌شده", max_length=500, blank=True)
    other_status = models.CharField("شرح سایر وضعیت‌ها", max_length=255, blank=True)
    person = models.ForeignKey(
        "records.Person",
        verbose_name="شخص",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_index=True,
        related_name="judicials",
    )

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
    person_field = "violator_name"
    violator_name = models.CharField("نام متخلف", max_length=200, db_index=True)
    violation_type = models.CharField("نوع تخلف", max_length=150, db_index=True)
    released_area = models.DecimalField(
        "مساحت آزادسازی شده", max_digits=14, decimal_places=2, help_text="هکتار"
    )
    registered_by = models.CharField("کاربر ثبت کننده", max_length=200, blank=True, db_index=True)
    person = models.ForeignKey(
        "records.Person",
        verbose_name="شخص",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        db_index=True,
        related_name="releases",
    )

    class Meta(SectionRecord.Meta):
        verbose_name = "آزادسازی"
        verbose_name_plural = "آزادسازی"

    @property
    def released_area_display(self) -> str:
        from apps.core.jalali import format_number

        return f"{format_number(self.released_area, 2)} هکتار"


# ---------------------------------------------------------------------- اشخاص
class Person(models.Model):
    """مدل مرکزی اشخاص برای تجمیع سوابق همه بخش‌های سامانه."""

    full_name = models.CharField("نام کامل شخص", max_length=200, db_index=True)
    normalized_name = models.CharField("نام یکسان‌سازی‌شده", max_length=200, db_index=True, blank=True)
    father_name = models.CharField("نام پدر", max_length=200, blank=True)
    national_id = models.CharField(
        "کد ملی", max_length=10, null=True, blank=True, unique=True, db_index=True
    )
    description = models.TextField("توضیحات", blank=True)
    created_at = models.DateTimeField("تاریخ ایجاد", auto_now_add=True)
    updated_at = models.DateTimeField("آخرین ویرایش", auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر ایجادکننده",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        verbose_name = "شخص"
        verbose_name_plural = "اشخاص"
        ordering = ["full_name", "id"]
        indexes = [models.Index(fields=["normalized_name"])]

    def __str__(self):
        return self.full_name

    def save(self, *args, **kwargs):
        from .persons import normalize_person_name

        self.normalized_name = normalize_person_name(self.full_name)
        super().save(*args, **kwargs)

    @property
    def persian_created_at(self):
        return jalali_str(self.created_at)


# ------------------------------------------------------- فایل‌های پیوست شخص
PERSON_FILE_CATEGORY_AUTOCAD = "autocad"
PERSON_FILE_CATEGORY_GOOGLE_EARTH = "google_earth"
PERSON_FILE_CATEGORY_DOCUMENTS = "documents"
PERSON_FILE_CATEGORIES = [
    (PERSON_FILE_CATEGORY_AUTOCAD, "فایل‌های اتوکد"),
    (PERSON_FILE_CATEGORY_GOOGLE_EARTH, "فایل‌های Google Earth"),
    (PERSON_FILE_CATEGORY_DOCUMENTS, "سایر مستندات"),
]
PERSON_FILE_CATEGORY_EXTENSIONS = {
    PERSON_FILE_CATEGORY_AUTOCAD: {"dwg", "dxf"},
    PERSON_FILE_CATEGORY_GOOGLE_EARTH: {"kmz", "kml"},
}


def person_file_category(extension: str) -> str:
    """تعیین دسته فایل فقط بر اساس پسوند (سمت سرور) — پیش‌فرض: سایر مستندات."""
    ext = (extension or "").lower().lstrip(".")
    for category, extensions in PERSON_FILE_CATEGORY_EXTENSIONS.items():
        if ext in extensions:
            return category
    return PERSON_FILE_CATEGORY_DOCUMENTS


def person_file_upload_to(instance, filename):
    """مسیر ذخیره‌سازی امن و یکتا مستقل از نام اصلی ارسالی کاربر."""
    extension = os.path.splitext(filename)[1].lower()
    if not extension or len(extension) > 12 or not all(ch.isalnum() or ch == "." for ch in extension):
        extension = ""
    person_part = instance.person_id or 0
    return f"person_files/{person_part}/{date.today():%Y/%m}/{uuid.uuid4().hex}{extension}"


class PersonFile(models.Model):
    """یک فایل پیوست متعلق به پرونده شخص با دسته و توضیحات مستقل."""

    person = models.ForeignKey(
        Person,
        verbose_name="شخص",
        on_delete=models.CASCADE,
        related_name="files",
    )
    file = models.FileField("فایل", upload_to=person_file_upload_to, max_length=255)
    original_name = models.CharField("نام اصلی فایل", max_length=255)
    extension = models.CharField("پسوند", max_length=20)
    category = models.CharField("دسته فایل", max_length=20, choices=PERSON_FILE_CATEGORIES, db_index=True)
    description = models.TextField("توضیحات", blank=True)
    size = models.PositiveBigIntegerField("حجم فایل (بایت)", default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر بارگذاری‌کننده",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    uploaded_at = models.DateTimeField("تاریخ و زمان بارگذاری", auto_now_add=True)

    class Meta:
        verbose_name = "فایل پیوست شخص"
        verbose_name_plural = "فایل‌های پیوست اشخاص"
        ordering = ["uploaded_at", "id"]
        indexes = [models.Index(fields=["person", "category"])]

    def __str__(self):
        return self.original_name

    @property
    def persian_uploaded_at(self):
        return jalali_str(self.uploaded_at)

    @property
    def extension_display(self) -> str:
        return (self.extension or "").upper()

    @property
    def size_display(self) -> str:
        return format_file_size(self.size)


def format_file_size(size_value) -> str:
    """نمایش خوانای حجم فایل."""
    size = float(size_value or 0)
    for unit in ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"]:
        if size < 1024 or unit == "گیگابایت":
            return f"{size:.0f} {unit}" if unit == "بایت" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} گیگابایت"


# ---------------------------------------------------------------------- تصاویر
def photo_upload_to(instance, filename):
    extension = os.path.splitext(filename)[1].lower()
    return f"images/{date.today():%Y/%m}/{uuid.uuid4().hex}{extension}"


def photo_thumbnail_upload_to(instance, filename):
    extension = os.path.splitext(filename)[1].lower() or ".jpg"
    return f"images/thumbs/{date.today():%Y/%m}/{uuid.uuid4().hex}{extension}"


class PhotoSet(models.Model):
    """مجموعه تصاویر یک موضوع برای یک شخص و یک رودخانه/منطقه."""

    person = models.ForeignKey(
        Person,
        verbose_name="شخص",
        on_delete=models.PROTECT,
        related_name="photo_sets",
        null=True,
        blank=True,
    )
    river = models.CharField("رودخانه", max_length=120, db_index=True)
    region = models.CharField("منطقه – روستا", max_length=200, db_index=True)
    subject = models.CharField("موضوع", max_length=150, db_index=True)
    date = models.DateField("تاریخ ثبت", db_index=True)
    description = models.TextField("توضیحات کلی", blank=True)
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

    class Meta:
        verbose_name = "مجموعه تصاویر"
        verbose_name_plural = "مجموعه‌های تصاویر"
        ordering = ["-date", "-id"]
        indexes = [
            models.Index(fields=["river", "date"]),
            models.Index(fields=["subject", "date"]),
            models.Index(fields=["region"]),
        ]

    def __str__(self):
        person_name = self.person.full_name if self.person else "بدون شخص"
        return f"{person_name} - {self.subject} - {jalali_str(self.date)}"

    @property
    def persian_date(self) -> str:
        return jalali_str(self.date)

    @property
    def photo_count(self) -> int:
        return self.photos.count()


class Photo(models.Model):
    """یک تصویر متعلق به مجموعه تصاویر همراه توضیحات اختصاصی خود."""

    photoset = models.ForeignKey(
        PhotoSet,
        verbose_name="مجموعه تصاویر",
        on_delete=models.CASCADE,
        related_name="photos",
    )
    file = models.ImageField("فایل تصویر", upload_to=photo_upload_to, max_length=255)
    thumbnail = models.ImageField("بندانگشتی", upload_to=photo_thumbnail_upload_to, max_length=255, blank=True)
    original_name = models.CharField("نام اصلی فایل", max_length=255)
    description = models.TextField("توضیحات تصویر", blank=True)
    size = models.PositiveBigIntegerField("حجم فایل (بایت)", default=0)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="کاربر بارگذاری‌کننده",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    uploaded_at = models.DateTimeField("تاریخ بارگذاری", auto_now_add=True)

    class Meta:
        verbose_name = "تصویر"
        verbose_name_plural = "تصاویر"
        ordering = ["id"]
        indexes = [models.Index(fields=["photoset", "id"])]

    def __str__(self):
        return self.original_name or self.description[:40] or f"تصویر {self.pk}"

    @property
    def size_display(self) -> str:
        size = float(self.size or 0)
        for unit in ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"]:
            if size < 1024 or unit == "گیگابایت":
                return f"{size:.0f} {unit}" if unit == "بایت" else f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} گیگابایت"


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
