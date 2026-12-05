"""محاسبه آمار و گزارش‌های تجمیعی شش بخش."""
from __future__ import annotations

from decimal import Decimal

from django.db.models import Count, Sum, Q

from apps.core.jalali import jalali_year, jalali_year_bounds, to_jalali, to_persian_digits
from apps.records.registry import SECTIONS


def _base_queryset(section: dict, filters: dict | None = None):
    queryset = section["model"].objects.all()
    filters = filters or {}
    if filters.get("year"):
        try:
            start, end = jalali_year_bounds(int(filters["year"]))
            queryset = queryset.filter(date__gte=start, date__lt=end)
        except (TypeError, ValueError):
            pass
    if filters.get("river"):
        queryset = queryset.filter(river__iexact=filters["river"])
    return queryset


def section_counts(user=None, filters: dict | None = None) -> list[dict]:
    """تعداد رکوردهای هر بخش به همراه اطلاعات ظاهری کارت."""
    cards = []
    for key, section in SECTIONS.items():
        if user is not None and not user.can_access(key):
            continue
        count = _base_queryset(section, filters).count()
        cards.append(
            {
                "key": key,
                "title": section["title"],
                "singular": section["singular"],
                "icon": section["icon"],
                "description": section["description"],
                "count": count,
            }
        )
    return cards


def total_released_area(user=None, filters: dict | None = None) -> Decimal:
    if user is not None and not user.can_access("release"):
        return Decimal("0")
    result = _base_queryset(SECTIONS["release"], filters).aggregate(total=Sum("released_area"))
    return result["total"] or Decimal("0")


def stats_by_river(user=None, filters: dict | None = None) -> list[dict]:
    """تفکیک تعداد رکوردها بر اساس رودخانه."""
    rows: dict[str, dict] = {}
    for key, section in SECTIONS.items():
        if user is not None and not user.can_access(key):
            continue
        queryset = _base_queryset(section, filters).values("river").annotate(total=Count("id"))
        for row in queryset:
            river = row["river"] or "نامشخص"
            entry = rows.setdefault(
                river,
                {"river": river, "total": 0, "sections": {name: 0 for name in SECTIONS}},
            )
            entry["sections"][key] = row["total"]
            entry["total"] += row["total"]
    return sorted(rows.values(), key=lambda item: item["total"], reverse=True)


def stats_by_year(user=None, filters: dict | None = None) -> list[dict]:
    """تفکیک تعداد رکوردها بر اساس سال شمسی."""
    rows: dict[int, dict] = {}
    for key, section in SECTIONS.items():
        if user is not None and not user.can_access(key):
            continue
        queryset = _base_queryset(section, filters).only("date")
        for item in queryset.iterator():
            year = jalali_year(item.date)
            if not year:
                continue
            entry = rows.setdefault(
                year, {"year": year, "label": to_persian_digits(year), "total": 0, "sections": {name: 0 for name in SECTIONS}}
            )
            entry["sections"][key] += 1
            entry["total"] += 1
    return [rows[year] for year in sorted(rows.keys(), reverse=True)]


def available_years(user=None) -> list[int]:
    years: set[int] = set()
    for key, section in SECTIONS.items():
        if user is not None and not user.can_access(key):
            continue
        for value in section["model"].objects.values_list("date", flat=True):
            if value:
                years.add(to_jalali(value).year)
    return sorted(years, reverse=True)


def released_area_by_river(user=None, filters: dict | None = None) -> list[dict]:
    if user is not None and not user.can_access("release"):
        return []
    queryset = (
        _base_queryset(SECTIONS["release"], filters)
        .values("river")
        .annotate(total=Sum("released_area"))
        .order_by("-total")
    )
    return [
        {"river": row["river"] or "نامشخص", "total": float(row["total"] or 0)}
        for row in queryset
    ]


def dashboard_context(user, year=None, river=None) -> dict:
    filters = {"year": year, "river": river}
    cards = section_counts(user, filters)
    by_river = stats_by_river(user, filters)
    by_year = stats_by_year(user, filters)
    return {
        "cards": cards,
        "by_river": by_river,
        "by_year": by_year,
        "total_records": sum(card["count"] for card in cards),
        "released_area": total_released_area(user, filters),
        "released_by_river": released_area_by_river(user, filters),
        "total_attachments": _attachments_count(user),
        "year": year,
        "river": river,
        "years": available_years(user),
        "section_keys": list(SECTIONS.keys()),
        "section_titles": {key: meta["title"] for key, meta in SECTIONS.items()},
    }


def _attachments_count(user) -> int:
    from apps.records.models import Attachment

    if user.is_manager:
        return Attachment.objects.count()
    return Attachment.objects.filter(
        content_type__model__in=[section["model"]._meta.model_name for section in SECTIONS.values() if user.can_access(section["key"])]
    ).count()


def river_chart_data(by_river: list[dict]) -> dict:
    return {
        "labels": [row["river"] for row in by_river],
        "values": [row["total"] for row in by_river],
    }


def section_chart_data(cards: list[dict]) -> dict:
    return {
        "labels": [card["title"] for card in cards],
        "values": [card["count"] for card in cards],
    }


def year_chart_data(by_year: list[dict]) -> dict:
    ordered = list(reversed(by_year))
    return {
        "labels": [row["label"] for row in ordered],
        "values": [row["total"] for row in ordered],
    }
