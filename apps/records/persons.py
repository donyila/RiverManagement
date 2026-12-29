"""سرویس مرکزی اشخاص: یکسان‌سازی نام، جست‌وجو، اتصال رکوردها، ادغام و شمارش سوابق."""
from __future__ import annotations

import re

from django.db import connection, transaction
from django.db.models import Count

from apps.core.jalali import normalize_digits, normalize_persian_text, to_persian_digits

# بخش‌هایی که نام شخص دارند: (کلید بخش، related_name روی Person، نام فیلد نام)
PERSON_SOURCES = [
    ("announcement", "announcements", "violator_name"),
    ("inquiry", "inquiries", "applicant_name"),
    ("samab", "samabs", "applicant_name"),
    ("judicial", "judicials", "violator_name"),
    ("release", "releases", "violator_name"),
]
PERSON_SECTION_KEYS = [key for key, _related, _field in PERSON_SOURCES]

# کمینه طول عبارت یکسان‌سازی‌شده برای جست‌وجوی پیشنهاد
MIN_SEARCH_LENGTH = 3
SEARCH_RESULT_LIMIT = 10

# نویسه‌های عربی/فارسی که در مقایسه نام یکسان در نظر گرفته می‌شوند
_EXTRA_MAP = {
    "ى": "ی",
    "ئ": "ی",
    "ؤ": "و",
    "ۀ": "ه",
    "ة": "ه",
    "أ": "ا",
    "إ": "ا",
    "ٱ": "ا",
    "\u200c": " ",  # نیم‌فاصله
    "\u200d": "",
    "\u064b": "",  # اعراب
    "\u064c": "",
    "\u064d": "",
    "\u064e": "",
    "\u064f": "",
    "\u0650": "",
    "\u0651": "",
    "\u0652": "",
    "\u0640": "",  # کشیده
}


def normalize_person_name(value: str) -> str:
    """نام شخص را برای مقایسه و جلوگیری از تکرار یکسان‌سازی می‌کند."""
    text = normalize_digits(str(value or ""))
    for src, dst in _EXTRA_MAP.items():
        text = text.replace(src, dst)
    text = normalize_persian_text(text)
    text = " ".join(text.split())
    return text.strip().lower()


# ------------------------------------------------------------------ کد ملی
NATIONAL_ID_LENGTH = 10
NATIONAL_ID_FORMAT_ERROR = "کد ملی باید دقیقاً ۱۰ رقم باشد."
NATIONAL_ID_INVALID_ERROR = "کد ملی وارد شده معتبر نیست."
NATIONAL_ID_DUPLICATE_ERROR = "این کد ملی برای شخص دیگری ثبت شده است."


def normalize_national_id(value) -> str:
    """ارقام فارسی/عربی را به لاتین تبدیل و فاصله‌های اطراف را حذف می‌کند."""
    return normalize_digits(str(value or "")).strip()


def validate_national_id(value) -> str | None:
    """کد ملی را اعتبارسنجی می‌کند؛ مقدار خالی None برمی‌گردد.

    در صورت نامعتبر بودن ValueError با پیام فارسی می‌دهد.
    """
    digits = normalize_national_id(value)
    if not digits:
        return None
    if not re.fullmatch(r"\d{%d}" % NATIONAL_ID_LENGTH, digits):
        raise ValueError(NATIONAL_ID_FORMAT_ERROR)
    if len(set(digits)) == 1:
        raise ValueError(NATIONAL_ID_INVALID_ERROR)
    total = sum(int(digits[i]) * (10 - i) for i in range(9))
    remainder = total % 11
    check = remainder if remainder < 2 else 11 - remainder
    if int(digits[9]) != check:
        raise ValueError(NATIONAL_ID_INVALID_ERROR)
    return digits


def mask_national_id(value) -> str:
    """نمایش امن کد ملی برای پیشنهادهای جست‌وجو: فقط چهار رقم آخر."""
    digits = normalize_national_id(value)
    if len(digits) != NATIONAL_ID_LENGTH:
        return ""
    return "******" + to_persian_digits(digits[-4:])


# -------------------------------------------------------------- جست‌وجو
def _person_option(person) -> dict:
    return {
        "id": person.pk,
        "full_name": person.full_name,
        "father_name": person.father_name or "",
        "national_id_masked": mask_national_id(person.national_id),
    }


def search_persons(query: str, limit: int = SEARCH_RESULT_LIMIT) -> list[dict]:
    """جست‌وجوی اشخاص فقط بر اساس نام (ابتدای نام یا بخش میانی).

    نام پدر و کد ملی در جست‌وجو دخالت ندارند و نبود آن‌ها مانع نمایش نتیجه نیست.
    """
    from .models import Person

    normalized = normalize_person_name(query)
    if len(normalized) < MIN_SEARCH_LENGTH:
        return []
    queryset = (
        Person.objects.filter(normalized_name__contains=normalized)
        .order_by("full_name", "id")[:100]
    )
    unique: dict[str, object] = {}
    for person in queryset:
        key = person.normalized_name
        if not key or key in unique:
            continue
        unique[key] = person
    persons = sorted(
        unique.values(),
        key=lambda p: (
            0 if p.normalized_name.startswith(normalized) else 1,
            p.full_name,
            p.pk,
        ),
    )
    return [_person_option(person) for person in persons[: max(1, int(limit))]]


def find_person_by_name(value: str):
    from .models import Person

    normalized = normalize_person_name(value)
    if not normalized:
        return None
    return Person.objects.filter(normalized_name=normalized).order_by("id").first()


def find_similar_persons(value: str, exclude_pk=None) -> list:
    """اشخاص با نام کاملاً یکسان (پس از یکسان‌سازی)."""
    from .models import Person

    normalized = normalize_person_name(value)
    if not normalized:
        return []
    queryset = Person.objects.filter(normalized_name=normalized)
    if exclude_pk:
        queryset = queryset.exclude(pk=exclude_pk)
    return list(queryset.order_by("id"))


def _lock_person_name(normalized: str) -> None:
    """قفل تراکنشی برای جلوگیری از ساخت هم‌زمان شخص تکراری در PostgreSQL."""
    if connection.vendor == "postgresql":
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [normalized])


def resolve_person(value: str, *, create: bool = True):
    """شخص موجود با نام یکسان را برمی‌گرداند؛ در غیر این صورت شخص جدید می‌سازد."""
    from .models import Person

    normalized = normalize_person_name(value)
    if not normalized:
        return None
    existing = Person.objects.filter(normalized_name=normalized).order_by("id").first()
    if existing:
        return existing
    if not create:
        return None
    with transaction.atomic():
        _lock_person_name(normalized)
        existing = Person.objects.filter(normalized_name=normalized).order_by("id").first()
        if existing:
            return existing
        name = normalize_persian_text(value)[:200]
        return Person.objects.create(full_name=name, normalized_name=normalized)


def link_record_person(record) -> None:
    """اتصال رکورد به شخص مرکزی بر اساس نام آن؛ بدون تغییر فیلد نام.

    اگر فرم تصمیم شخص را مشخص کرده باشد (`_person_locked`) اتصال دست‌نخورده می‌ماند.
    """
    field_name = getattr(record, "person_field", None)
    if not field_name:
        return
    if getattr(record, "_person_locked", False):
        return
    raw_name = getattr(record, field_name, "") or ""
    normalized = normalize_person_name(raw_name)
    if not normalized:
        record.person = None
        return
    current = record.person if getattr(record, "person_id", None) else None
    if current is not None and current.normalized_name == normalized:
        return
    existing = resolve_person(raw_name)
    if existing is not None:
        record.person = existing


def person_queryset_with_counts():
    """کوئری فهرست اشخاص همراه با تعداد سوابق هر بخش در یک کوئری."""
    from django.db.models import F, Value
    from django.db.models.functions import Coalesce

    from .models import Person

    annotations = {
        f"{key}_count": Count(related, distinct=True)
        for key, related, _field in PERSON_SOURCES
    }
    annotations["photo_set_count"] = Count("photo_sets", distinct=True)
    queryset = Person.objects.annotate(**annotations)
    total_sources = [F(f"{key}_count") for key in PERSON_SECTION_KEYS]
    total_sources.append(F("photo_set_count"))
    total_expression = Coalesce(total_sources[0], Value(0))
    for expression in total_sources[1:]:
        total_expression = total_expression + Coalesce(expression, Value(0))
    return queryset.annotate(total_records=total_expression)


def person_counts(person) -> dict:
    """تعداد سوابق هر بخش برای یک شخص."""
    from .models import Person

    annotated = Person.objects.filter(pk=person.pk).annotate(
        **{f"{key}_count": Count(related, distinct=True) for key, related, _field in PERSON_SOURCES},
        photo_set_count=Count("photo_sets", distinct=True),
    ).first()
    counts = {key: getattr(annotated, f"{key}_count", 0) for key in PERSON_SECTION_KEYS}
    counts["images"] = getattr(annotated, "photo_set_count", 0)
    counts["total"] = sum(counts[key] for key in PERSON_SECTION_KEYS) + counts["images"]
    return counts


def records_for_person(person, section_key: str):
    """رکوردهای اصلی یک بخش برای یک شخص (بدون کپی جداگانه)."""
    from .models import Announcement, Inquiry, Judicial, Release, Samab

    mapping = {
        "announcement": Announcement,
        "inquiry": Inquiry,
        "samab": Samab,
        "judicial": Judicial,
        "release": Release,
    }
    model = mapping.get(section_key)
    if model is None:
        return None
    return model.objects.filter(person=person)


@transaction.atomic
def merge_persons(source, target) -> dict:
    """ادغام شخص source در target با حفظ همه سوابق، تصاویر، فایل‌ها و اطلاعات تکمیلی."""
    from .models import Person, PhotoSet

    if source.pk == target.pk:
        raise ValueError("شخص مبدأ و مقصد نباید یکسان باشند.")
    moved = {}
    for key, _related, _field in PERSON_SOURCES:
        model = records_for_person(source, key).model
        count = model.objects.filter(person=source).update(person=target)
        moved[key] = count
    moved["images"] = PhotoSet.objects.filter(person=source).update(person=target)

    update_fields = []
    note = (source.description or "").strip()
    if note and note not in (target.description or ""):
        target.description = ((target.description or "").strip() + "\n" + note).strip()
        update_fields.append("description")
    if not (target.father_name or "").strip() and (source.father_name or "").strip():
        target.father_name = source.father_name.strip()
        update_fields.append("father_name")
        moved["father_name_transferred"] = True
    else:
        moved["father_name_transferred"] = False

    source_nid = (source.national_id or "").strip() or None
    target_nid = (target.national_id or "").strip() or None
    moved["national_id_transferred"] = False
    moved["national_id_conflict"] = False
    if source_nid:
        if not target_nid:
            occupied = (
                Person.objects.filter(national_id=source_nid)
                .exclude(pk__in=[source.pk, target.pk])
                .exists()
            )
            if not occupied:
                # ابتدا از شخص مبدأ پاک می‌شود تا قید یکتایی نقض نشود
                Person.objects.filter(pk=source.pk).update(national_id=None)
                target.national_id = source_nid
                update_fields.append("national_id")
                moved["national_id_transferred"] = True
        elif target_nid != source_nid:
            # تعارض کد ملی: مقدار شخص اصلی حفظ می‌شود و بازنویسی نمی‌شود
            moved["national_id_conflict"] = True
            Person.objects.filter(pk=source.pk).update(national_id=None)

    if update_fields:
        update_fields.append("updated_at")
        target.save(update_fields=update_fields)
    Person.objects.filter(pk=source.pk).delete()
    return moved
