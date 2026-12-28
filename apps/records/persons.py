"""سرویس مرکزی اشخاص: یکسان‌سازی نام، اتصال رکوردها، ادغام و شمارش سوابق."""
from __future__ import annotations

from django.db import transaction
from django.db.models import Count

from apps.core.jalali import normalize_digits, normalize_persian_text

# بخش‌هایی که نام شخص دارند: (کلید بخش، related_name روی Person، نام فیلد نام)
PERSON_SOURCES = [
    ("announcement", "announcements", "violator_name"),
    ("inquiry", "inquiries", "applicant_name"),
    ("samab", "samabs", "applicant_name"),
    ("judicial", "judicials", "violator_name"),
    ("release", "releases", "violator_name"),
]
PERSON_SECTION_KEYS = [key for key, _related, _field in PERSON_SOURCES]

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
    return Person.objects.create(full_name=normalize_persian_text(value)[:200], normalized_name=normalized)


def link_record_person(record) -> None:
    """اتصال رکورد به شخص مرکزی بر اساس نام آن؛ بدون تغییر فیلد نام."""
    field_name = getattr(record, "person_field", None)
    if not field_name:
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
    """ادغام شخص source در target با حفظ همه سوابق، تصاویر و فایل‌ها."""
    from .models import Person, PhotoSet

    if source.pk == target.pk:
        raise ValueError("شخص مبدأ و مقصد نباید یکسان باشند.")
    moved = {}
    for key, _related, _field in PERSON_SOURCES:
        model = records_for_person(source, key).model
        count = model.objects.filter(person=source).update(person=target)
        moved[key] = count
    moved["images"] = PhotoSet.objects.filter(person=source).update(person=target)
    note = (source.description or "").strip()
    if note and note not in (target.description or ""):
        target.description = ((target.description or "").strip() + "\n" + note).strip()
        target.save(update_fields=["description", "updated_at"])
    Person.objects.filter(pk=source.pk).delete()
    return moved
