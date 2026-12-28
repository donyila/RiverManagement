"""تعریف متمرکز شش بخش اطلاعاتی سامانه.

هر بخش شامل عنوان، مدل، فرم، ستون‌های جدول، فیلدهای صفحه جزئیات، ستون‌های
خروجی اکسل و فیلدهای قابل جستجو است تا سایر ماژول‌ها (جدول‌ها، جستجو،
گزارش‌گیری و اکسل) به‌صورت یکسان و بدون تکرار کد عمل کنند.
"""
from django.http import Http404
from django.utils.module_loading import import_string

from .models import Announcement, Inquiry, Judicial, Release, Samab, Visit

# نوع ستون‌ها در خروجی اکسل: text | date | number | area | bool
SECTIONS = {
    "announcement": {
        "key": "announcement",
        "title": "اخطاریه‌ها",
        "singular": "اخطاریه",
        "icon": "megaphone",
        "description": "ثبت و پیگیری اخطاریه‌های صادر شده برای متخلفان",
        "model": Announcement,
        "form": "apps.records.forms.AnnouncementForm",
        "list_fields": [
            ("row_number", "ردیف"),
            ("violator_name", "نام متخلف"),
            ("persian_date", "تاریخ"),
            ("river", "رودخانه"),
            ("violation_type", "نوع تخلف"),
            ("region", "منطقه – روستا"),
            ("archive_no", "بایگانی"),
        ],
        "detail_fields": [
            ("نام متخلف", "violator_name"),
            ("تاریخ", "persian_date"),
            ("رودخانه", "river"),
            ("UTM-X", "utm_x_display"),
            ("UTM-Y", "utm_y_display"),
            ("منطقه – روستا", "region"),
            ("نوع تخلف", "violation_type"),
            ("صادر کننده اخطاریه", "issuer_name"),
            ("بایگانی", "archive_no"),
        ],
        "export_columns": [
            ("ردیف", "row_number", "number"),
            ("نام متخلف", "violator_name", "text"),
            ("تاریخ", "persian_date", "text"),
            ("رودخانه", "river", "text"),
            ("UTM-X", "utm_x", "utm_x"),
            ("UTM-Y", "utm_y", "utm_y"),
            ("منطقه – روستا", "region", "text"),
            ("نوع تخلف", "violation_type", "text"),
            ("صادر کننده اخطاریه", "issuer_name", "text"),
            ("بایگانی", "archive_no", "text"),
        ],
        "search_fields": [
            "violator_name",
            "river",
            "region",
            "violation_type",
            "issuer_name",
            "archive_no",
        ],
        "filters": {"violator": True, "violation_type": True},
    },
    "visit": {
        "key": "visit",
        "title": "بازدیدها",
        "singular": "بازدید",
        "icon": "binoculars",
        "description": "سوابق بازدیدهای میدانی کارشناسان از رودخانه‌ها",
        "model": Visit,
        "form": "apps.records.forms.VisitForm",
        "list_fields": [
            ("row_number", "ردیف"),
            ("visit_location", "محل بازدید"),
            ("persian_date", "تاریخ"),
            ("river", "رودخانه"),
            ("inspector_name", "کارشناس بازدید کننده"),
            ("driver_name", "راننده"),
            ("archive_no", "بایگانی"),
        ],
        "detail_fields": [
            ("محل بازدید", "visit_location"),
            ("تاریخ", "persian_date"),
            ("رودخانه", "river"),
            ("کارشناس بازدید کننده", "inspector_name"),
            ("راننده", "driver_name"),
            ("بایگانی", "archive_no"),
        ],
        "export_columns": [
            ("ردیف", "row_number", "number"),
            ("محل بازدید", "visit_location", "text"),
            ("تاریخ", "persian_date", "text"),
            ("رودخانه", "river", "text"),
            ("کارشناس بازدید کننده", "inspector_name", "text"),
            ("راننده", "driver_name", "text"),
            ("بایگانی", "archive_no", "text"),
        ],
        "search_fields": ["visit_location", "river", "inspector_name", "driver_name", "archive_no"],
        "filters": {},
    },
    "inquiry": {
        "key": "inquiry",
        "title": "استعلامات",
        "singular": "استعلام",
        "icon": "chat-dots",
        "description": "استعلام‌های دریافتی و وضعیت ثبت در سامیر",
        "model": Inquiry,
        "form": "apps.records.forms.InquiryForm",
        "list_fields": [
            ("row_number", "ردیف"),
            ("applicant_name", "نام متقاضی"),
            ("persian_date", "تاریخ"),
            ("river", "رودخانه"),
            ("reference_authority", "مرجع استعلام گیرنده"),
            ("samir_label", "ثبت سامیر"),
            ("archive_no", "بایگانی"),
        ],
        "detail_fields": [
            ("نام متقاضی", "applicant_name"),
            ("تاریخ", "persian_date"),
            ("رودخانه", "river"),
            ("منطقه – روستا", "region"),
            ("مرجع استعلام گیرنده", "reference_authority"),
            ("ثبت سامیر", "samir_label"),
            ("کاربر ثبت کننده", "registered_by"),
            ("بایگانی", "archive_no"),
        ],
        "export_columns": [
            ("ردیف", "row_number", "number"),
            ("نام متقاضی", "applicant_name", "text"),
            ("تاریخ", "persian_date", "text"),
            ("رودخانه", "river", "text"),
            ("منطقه – روستا", "region", "text"),
            ("مرجع استعلام گیرنده", "reference_authority", "text"),
            ("ثبت سامیر", "samir_label", "text"),
            ("کاربر ثبت کننده", "registered_by", "text"),
            ("بایگانی", "archive_no", "text"),
        ],
        "search_fields": [
            "applicant_name",
            "river",
            "region",
            "reference_authority",
            "registered_by",
            "archive_no",
        ],
        "filters": {"applicant": True, "samir": True},
    },
    "samab": {
        "key": "samab",
        "title": "ساماب",
        "singular": "ساماب",
        "icon": "water",
        "description": "سوابق ثبت شده در ساماب و موقعیت اراضی نسبت به بستر و احاریم",
        "model": Samab,
        "form": "apps.records.forms.SamabForm",
        "list_fields": [
            ("row_number", "ردیف"),
            ("applicant_name", "نام متقاضی"),
            ("persian_date", "تاریخ"),
            ("river", "رودخانه"),
            ("subscription_no_display", "شماره اشتراک"),
            ("opinion_no", "شماره نظریه"),
            ("archive_no", "بایگانی"),
        ],
        "detail_fields": [
            ("نام متقاضی", "applicant_name"),
            ("تاریخ", "persian_date"),
            ("رودخانه", "river"),
            ("منطقه – روستا", "region"),
            ("شماره اشتراک", "subscription_no_display"),
            ("شماره نظریه", "opinion_no"),
            ("مساحت کل (هکتار)", "total_area"),
            ("واقع در بستر سیلابی (هکتار)", "flood_plain_area"),
            ("واقع در حریم کمی (هکتار)", "quantitative_buffer_area"),
            ("واقع در حریم کیفی (هکتار)", "qualitative_buffer_area"),
            ("خارج از بستر و حریم (هکتار)", "outside_buffer_area"),
            ("کاربر ثبت کننده", "registered_by"),
            ("بایگانی", "archive_no"),
        ],
        "export_columns": [
            ("ردیف", "row_number", "number"),
            ("نام متقاضی", "applicant_name", "text"),
            ("تاریخ", "persian_date", "text"),
            ("رودخانه", "river", "text"),
            ("منطقه – روستا", "region", "text"),
            ("شماره اشتراک", "subscription_no", "raw_number"),
            ("شماره نظریه", "opinion_no", "text"),
            ("مساحت کل (هکتار)", "total_area", "area"),
            ("مساحت واقع در بستر سیلابی (هکتار)", "flood_plain_area", "area"),
            ("مساحت واقع در حریم کمی (هکتار)", "quantitative_buffer_area", "area"),
            ("مساحت واقع در حریم کیفی (هکتار)", "qualitative_buffer_area", "area"),
            ("مساحت خارج از بستر و حریم (هکتار)", "outside_buffer_area", "area"),
            ("کاربر ثبت کننده", "registered_by", "text"),
            ("بایگانی", "archive_no", "text"),
        ],
        "search_fields": ["applicant_name", "river", "region", "opinion_no", "registered_by", "archive_no"],
        "filters": {"applicant": True, "subscription": True},
    },
    "judicial": {
        "key": "judicial",
        "title": "اقدامات قضایی",
        "singular": "اقدام قضایی",
        "icon": "gavel",
        "description": "پرونده‌های قضایی تشکیل شده و آخرین وضعیت آن‌ها",
        "model": Judicial,
        "form": "apps.records.forms.JudicialForm",
        "list_fields": [
            ("row_number", "ردیف"),
            ("violator_name", "نام متخلف"),
            ("persian_date", "تاریخ"),
            ("river", "رودخانه"),
            ("violation_type", "نوع تخلف"),
            ("last_status", "آخرین وضعیت"),
            ("archive_no", "بایگانی"),
        ],
        "detail_fields": [
            ("نام متخلف", "violator_name"),
            ("تاریخ", "persian_date"),
            ("رودخانه", "river"),
            ("منطقه – روستا", "region"),
            ("نوع تخلف", "violation_type"),
            ("آخرین وضعیت", "status_summary"),
            ("بایگانی", "archive_no"),
        ],
        "export_columns": [
            ("ردیف", "row_number", "number"),
            ("نام متخلف", "violator_name", "text"),
            ("تاریخ", "persian_date", "text"),
            ("رودخانه", "river", "text"),
            ("منطقه – روستا", "region", "text"),
            ("نوع تخلف", "violation_type", "text"),
            ("آخرین وضعیت", "last_status", "text"),
            ("بایگانی", "archive_no", "text"),
        ],
        "search_fields": ["violator_name", "river", "region", "violation_type", "last_status", "archive_no"],
        "filters": {"violator": True, "violation_type": True, "status": True},
    },
    "release": {
        "key": "release",
        "title": "آزادسازی",
        "singular": "آزادسازی",
        "icon": "unlock",
        "description": "عملیات آزادسازی بستر و حریم رودخانه‌ها",
        "model": Release,
        "form": "apps.records.forms.ReleaseForm",
        "list_fields": [
            ("row_number", "ردیف"),
            ("violator_name", "نام متخلف"),
            ("persian_date", "تاریخ"),
            ("river", "رودخانه"),
            ("violation_type", "نوع تخلف"),
            ("released_area", "مساحت (هکتار)"),
            ("archive_no", "بایگانی"),
        ],
        "detail_fields": [
            ("نام متخلف", "violator_name"),
            ("تاریخ", "persian_date"),
            ("رودخانه", "river"),
            ("منطقه – روستا", "region"),
            ("نوع تخلف", "violation_type"),
            ("مساحت آزادسازی شده", "released_area_display"),
            ("کاربر ثبت کننده", "registered_by"),
            ("بایگانی", "archive_no"),
        ],
        "export_columns": [
            ("ردیف", "row_number", "number"),
            ("نام متخلف", "violator_name", "text"),
            ("تاریخ", "persian_date", "text"),
            ("رودخانه", "river", "text"),
            ("منطقه – روستا", "region", "text"),
            ("نوع تخلف", "violation_type", "text"),
            ("مساحت آزادسازی شده (هکتار)", "released_area", "area"),
            ("کاربر ثبت کننده", "registered_by", "text"),
            ("بایگانی", "archive_no", "text"),
        ],
        "search_fields": [
            "violator_name",
            "river",
            "region",
            "violation_type",
            "registered_by",
            "archive_no",
        ],
        "filters": {"violator": True, "violation_type": True, "area": True},
    },
}

SECTION_BY_MODEL = {meta["model"]: key for key, meta in SECTIONS.items()}
SECTION_CHOICES = [(key, meta["title"]) for key, meta in SECTIONS.items()]

# بخش‌های مستقل جدید (ماژول‌های تصاویر و اشخاص) برای سطح دسترسی و منو
MODULE_CHOICES = [("images", "تصاویر"), ("persons", "اشخاص")]
ACCESS_CHOICES = SECTION_CHOICES + MODULE_CHOICES
ALL_ACCESS_KEYS = [key for key, _title in ACCESS_CHOICES]


def get_section(key: str) -> dict:
    try:
        return SECTIONS[key]
    except KeyError:
        raise Http404("بخش اطلاعاتی مورد نظر یافت نشد.")


def form_for(section: dict):
    return import_string(section["form"])


def all_sections(*, accessible_to=None) -> list[dict]:
    sections = list(SECTIONS.values())
    if accessible_to is not None:
        sections = [s for s in sections if accessible_to.can_access(s["key"])]
    return sections


def resolve_value(obj, attr: str):
    """مقدار یک فیلد را با پشتیبانی از property و متدهای نمایشی برمی‌گرداند."""
    if attr == "row_number":
        return getattr(obj, "_row_number", None)
    value = getattr(obj, attr, "")
    return value() if callable(value) else value
