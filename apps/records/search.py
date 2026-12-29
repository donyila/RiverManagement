"""موتور جستجو و اعمال فیلترهای مشترک روی سوابق همه بخش‌ها."""
from __future__ import annotations

import re

from django.db.models import Q

from apps.core.constants import OTHER_VALUE
from apps.core.jalali import (
    jalali_year_bounds,
    normalize_digits,
    normalize_persian_text,
    parse_jalali,
)
from django.core.exceptions import ValidationError

from .registry import SECTIONS

FILTER_KEYS = [
    "section",
    "q",
    "violator",
    "applicant",
    "river",
    "region",
    "violation_type",
    "year",
    "date_from",
    "date_to",
    "archive_no",
    "creator",
    "last_status",
    "samir",
    "subscription_no",
    # فیلترهای ماژول‌های اشخاص و تصاویر
    "person",
    "person_name",
    "father_name",
    "national_id",
    "subject",
    "description",
    "photo_description",
    "has_records",
]

# بخش‌های جستجوی مستقل (خارج از SECTIONS) که فقط در جستجو استفاده می‌شوند
PERSON_SEARCH_SECTION = {"key": "persons", "title": "اشخاص", "singular": "شخص"}
IMAGES_SEARCH_SECTION = {"key": "images", "title": "تصاویر", "singular": "مجموعه تصاویر"}
MODULE_SEARCH_SECTIONS = {
    "persons": PERSON_SEARCH_SECTION,
    "images": IMAGES_SEARCH_SECTION,
}

# فیلترهایی که بخش‌های سوابق (SECTIONS) از آن‌ها پشتیبانی نمی‌کنند
RECORD_EXTRA_UNSUPPORTED = (
    "person",
    "person_name",
    "father_name",
    "national_id",
    "subject",
    "description",
    "photo_description",
    "has_records",
)
PERSON_SUPPORTED_KEYS = {"q", "person_name", "father_name", "national_id", "has_records", "creator"}
IMAGE_SUPPORTED_KEYS = {
    "q",
    "person",
    "person_name",
    "river",
    "region",
    "subject",
    "year",
    "date_from",
    "date_to",
    "description",
    "photo_description",
    "creator",
}


def persian_regex(term: str) -> str:
    """الگوی منظم سازگار با ی/ک عربی، نیم‌فاصله و فاصله‌های متفاوت."""
    text = normalize_persian_text(normalize_digits(term or ""))
    parts: list[str] = []
    for char in text:
        if char in "یي":
            parts.append("[یي]")
        elif char in "کك":
            parts.append("[کك]")
        elif char in "هۀة":
            parts.append("[هۀة]")
        elif char in "اأإ":
            parts.append("[اأإ]")
        elif char == " " or char in "\u200c":
            # فاصله و نیم‌فاصله در داده و عبارت جستجو معادل در نظر گرفته می‌شوند
            if not parts or parts[-1] != r"[\s\u200c]*":
                parts.append(r"[\s\u200c]*")
        else:
            parts.append(re.escape(char))
    return "".join(parts)


def text_filter(fields, term) -> Q:
    """جستجوی عبارت ناقص در چند فیلد متنی."""
    query = Q()
    pattern = persian_regex(term)
    if not pattern:
        return query
    for field in fields:
        query |= Q(**{f"{field}__iregex": pattern})
    return query


def parse_filters(params) -> dict:
    """استخراج و اعتبارسنجی مقادیر فیلترها از درخواست."""
    filters = {}
    for key in FILTER_KEYS:
        value = (params.get(key) or "").strip()
        if key in {"date_from", "date_to"} and value:
            try:
                filters[key] = parse_jalali(value, "بازه زمانی")
            except ValidationError:
                filters[key] = None
            filters[f"{key}_raw"] = value
        elif value:
            filters[key] = normalize_digits(value) if key in {"year", "subscription_no"} else value
    return filters


def has_filters(filters: dict) -> bool:
    return any(filters.get(key) for key in FILTER_KEYS if key != "section")


def section_supports(section: dict, filters: dict) -> bool:
    """آیا بخش، فیلدهای فیلترهای اختصاصی انتخاب‌شده را دارد؟"""
    if any(filters.get(key) for key in RECORD_EXTRA_UNSUPPORTED):
        return False
    checks = {
        "violator": "violator",
        "applicant": "applicant",
        "violation_type": "violation_type",
        "last_status": "status",
        "samir": "samir",
        "subscription_no": "subscription",
    }
    flags = section.get("filters", {})
    for filter_key, flag in checks.items():
        if filters.get(filter_key) and not flags.get(flag):
            return False
    return True


def apply_filters(queryset, section: dict, filters: dict):
    """اعمال فیلترهای انتخاب‌شده روی کوئری یک بخش."""
    model = section["model"]
    field_names = {field.name for field in model._meta.get_fields()}

    q_value = filters.get("q")
    if q_value:
        queryset = queryset.filter(text_filter(section["search_fields"], q_value))

    if filters.get("river"):
        queryset = queryset.filter(river__iexact=normalize_persian_text(filters["river"]))
    if filters.get("region") and "region" in field_names:
        queryset = queryset.filter(text_filter(["region"], filters["region"]))
    if filters.get("archive_no") and "archive_no" in field_names:
        queryset = queryset.filter(text_filter(["archive_no"], filters["archive_no"]))
    if filters.get("violation_type") and "violation_type" in field_names:
        queryset = queryset.filter(violation_type__iexact=normalize_persian_text(filters["violation_type"]))
    if filters.get("violator") and "violator_name" in field_names:
        queryset = queryset.filter(text_filter(["violator_name"], filters["violator"]))
    if filters.get("applicant") and "applicant_name" in field_names:
        queryset = queryset.filter(text_filter(["applicant_name"], filters["applicant"]))
    if filters.get("last_status") and "last_status" in field_names:
        status_fields = ["last_status"]
        if "statuses" in field_names:
            status_fields.append("statuses")
        queryset = queryset.filter(text_filter(status_fields, filters["last_status"]))
    if filters.get("samir") and "samir_registered" in field_names:
        value = filters["samir"]
        if value in {"yes", "true", "1"}:
            queryset = queryset.filter(samir_registered=True)
        elif value in {"no", "false", "0"}:
            queryset = queryset.filter(samir_registered=False)
    if filters.get("subscription_no") and "subscription_no" in field_names:
        try:
            queryset = queryset.filter(subscription_no=int(filters["subscription_no"]))
        except (TypeError, ValueError):
            queryset = queryset.none()
    if filters.get("creator"):
        # «کاربر ثبت کننده» هم کاربر سامانه و هم فیلد متنی بخش را شامل می‌شود
        creator_query = text_filter(
            ["created_by__full_name", "created_by__username"], filters["creator"]
        )
        if "registered_by" in field_names:
            creator_query |= text_filter(["registered_by"], filters["creator"])
        queryset = queryset.filter(creator_query)
    if filters.get("year"):
        try:
            start, end = jalali_year_bounds(int(filters["year"]))
            queryset = queryset.filter(date__gte=start, date__lt=end)
        except (TypeError, ValueError):
            queryset = queryset.none()
    if filters.get("date_from"):
        queryset = queryset.filter(date__gte=filters["date_from"])
    if filters.get("date_to"):
        queryset = queryset.filter(date__lte=filters["date_to"])
    return queryset


def candidate_sections(user, filters: dict) -> list[dict]:
    """بخش‌های قابل جستجو بر اساس دسترسی کاربر و نوع فیلترها."""
    selected = filters.get("section")
    sections = []
    for key, section in SECTIONS.items():
        if not user.can_access(key):
            continue
        if selected and selected not in {"all", key}:
            continue
        if not section_supports(section, filters):
            continue
        sections.append(section)
    return sections


def _active_filter_keys(filters: dict) -> set[str]:
    return {
        key
        for key, value in filters.items()
        if value and key != "section" and not key.endswith("_raw")
    }


def candidate_person_search(user, filters: dict) -> bool:
    """آیا جستجوی اشخاص با دسترسی و فیلترهای انتخاب‌شده فعال است؟"""
    if not user.can_access("persons"):
        return False
    selected = filters.get("section")
    if selected and selected not in {"all", "persons"}:
        return False
    return _active_filter_keys(filters) <= PERSON_SUPPORTED_KEYS


def candidate_images_search(user, filters: dict) -> bool:
    """آیا جستجوی مجموعه تصاویر با دسترسی و فیلترهای انتخاب‌شده فعال است؟"""
    if not user.can_access("images"):
        return False
    selected = filters.get("section")
    if selected and selected not in {"all", "images"}:
        return False
    return _active_filter_keys(filters) <= IMAGE_SUPPORTED_KEYS


def apply_person_filters(queryset, filters: dict):
    """اعمال فیلترهای جستجوی اشخاص روی مدل Person."""
    from .persons import person_queryset_with_counts

    has_records = filters.get("has_records")
    if has_records in {"yes", "no"}:
        queryset = person_queryset_with_counts()
        queryset = queryset.filter(total_records__gt=0) if has_records == "yes" else queryset.filter(total_records=0)

    q_value = filters.get("q")
    if q_value:
        queryset = queryset.filter(
            text_filter(["full_name", "father_name"], q_value) | text_filter(["national_id"], q_value)
        )
    if filters.get("person_name"):
        queryset = queryset.filter(text_filter(["full_name"], filters["person_name"]))
    if filters.get("father_name"):
        queryset = queryset.filter(text_filter(["father_name"], filters["father_name"]))
    if filters.get("national_id"):
        queryset = queryset.filter(text_filter(["national_id"], filters["national_id"]))
    if filters.get("creator"):
        queryset = queryset.filter(
            text_filter(["created_by__full_name", "created_by__username"], filters["creator"])
        )
    return queryset


def apply_image_filters(queryset, filters: dict):
    """اعمال فیلترهای جستجوی مجموعه تصاویر روی مدل PhotoSet."""
    uses_photo_join = False
    q_value = filters.get("q")
    if q_value:
        queryset = queryset.filter(
            text_filter(["person__full_name", "river", "region", "subject", "description"], q_value)
            | text_filter(["photos__description"], q_value)
        )
        uses_photo_join = True
    if filters.get("photo_description"):
        queryset = queryset.filter(text_filter(["photos__description"], filters["photo_description"]))
        uses_photo_join = True
    if filters.get("person"):
        try:
            queryset = queryset.filter(person_id=int(filters["person"]))
        except (TypeError, ValueError):
            queryset = queryset.none()
    if filters.get("person_name"):
        queryset = queryset.filter(text_filter(["person__full_name"], filters["person_name"]))
    if filters.get("river"):
        queryset = queryset.filter(river__iexact=normalize_persian_text(filters["river"]))
    if filters.get("region"):
        queryset = queryset.filter(text_filter(["region"], filters["region"]))
    if filters.get("subject"):
        queryset = queryset.filter(text_filter(["subject"], filters["subject"]))
    if filters.get("description"):
        queryset = queryset.filter(text_filter(["description"], filters["description"]))
    if filters.get("creator"):
        queryset = queryset.filter(
            text_filter(["created_by__full_name", "created_by__username"], filters["creator"])
        )
    if filters.get("year"):
        try:
            start, end = jalali_year_bounds(int(filters["year"]))
            queryset = queryset.filter(date__gte=start, date__lt=end)
        except (TypeError, ValueError):
            queryset = queryset.none()
    if filters.get("date_from"):
        queryset = queryset.filter(date__gte=filters["date_from"])
    if filters.get("date_to"):
        queryset = queryset.filter(date__lte=filters["date_to"])
    if uses_photo_join:
        queryset = queryset.distinct()
    return queryset


def _result_sort_key(item: dict):
    obj = item["object"]
    if item.get("kind") == "person":
        return (obj.created_at.date(), obj.pk)
    return (obj.date, obj.pk)


def search_records(user, filters: dict) -> tuple[list[dict], dict]:
    """جستجو در بخش‌ها، اشخاص و تصاویر؛ خروجی فهرست نتایج و آمار هر بخش."""
    results: list[dict] = []
    counts: dict[str, int] = {}
    for section in candidate_sections(user, filters):
        queryset = apply_filters(section["model"].objects.all(), section, filters)
        count = queryset.count()
        counts[section["key"]] = count
        for obj in queryset.select_related("created_by", "updated_by")[:500]:
            results.append({"section": section, "object": obj, "kind": "record"})
    if candidate_person_search(user, filters):
        from .models import Person

        queryset = apply_person_filters(Person.objects.all(), filters).order_by("full_name", "id")
        counts["persons"] = queryset.count()
        for person in queryset.select_related("created_by")[:500]:
            results.append({"section": PERSON_SEARCH_SECTION, "object": person, "kind": "person"})
    if candidate_images_search(user, filters):
        from .models import PhotoSet

        queryset = apply_image_filters(PhotoSet.objects.all(), filters).order_by("-date", "-id")
        counts["images"] = queryset.count()
        for photoset in queryset.select_related("person", "created_by")[:500]:
            results.append({"section": IMAGES_SEARCH_SECTION, "object": photoset, "kind": "images"})
    results.sort(key=_result_sort_key, reverse=True)
    return results, counts


def rivers_in_use(querysets=None) -> list[str]:
    """فهرست رودخانه‌های ثبت‌شده (استاندارد + سفارشی) برای فیلترها."""
    from apps.core.constants import RIVER_NAMES

    names = list(RIVER_NAMES)
    for section in SECTIONS.values():
        for river in section["model"].objects.values_list("river", flat=True).distinct():
            river = (river or "").strip()
            if river and river not in names:
                names.append(river)
    return sorted(names)
