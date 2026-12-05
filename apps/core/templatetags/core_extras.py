"""فیلترها و برچسب‌های قالب برای نمایش فارسی داده‌ها."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from django import template
from django.http import QueryDict
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from apps.core.jalali import (
    format_number,
    jalali_datetime_str,
    jalali_str,
    to_persian_digits,
)

register = template.Library()


@register.filter(name="jalali")
def jalali(value):
    if isinstance(value, (date, datetime)):
        return jalali_str(value)
    return value if value not in (None, "") else "—"


@register.filter(name="jalali_dt")
def jalali_dt(value):
    if isinstance(value, datetime):
        return jalali_datetime_str(value)
    if isinstance(value, date):
        return jalali_str(value)
    return value if value not in (None, "") else "—"


@register.filter(name="fa")
def fa_digits(value):
    if value is None or value == "":
        return "—"
    return to_persian_digits(value)


@register.filter(name="fa_num")
def fa_number(value, decimals=0):
    if isinstance(value, Decimal):
        decimals = max(decimals, len(str(value).split(".")[-1]) if "." in str(value) else 0)
    try:
        decimals = int(decimals)
    except (TypeError, ValueError):
        decimals = 0
    return format_number(value, decimals)


@register.filter(name="get_item")
def get_item(mapping, key):
    if hasattr(mapping, "get"):
        return mapping.get(key, "")
    return ""


@register.filter(name="attr")
def get_attr(obj, name):
    from apps.records.registry import resolve_value

    return resolve_value(obj, name)


@register.filter(name="display")
def display_value(value):
    """نمایش خوانا برای انواع داده در جدول‌ها و صفحه جزئیات."""
    if value is None or value == "":
        return "—"
    if isinstance(value, bool):
        return "بله" if value else "خیر"
    if isinstance(value, datetime):
        return jalali_datetime_str(value)
    if isinstance(value, date):
        return jalali_str(value)
    if isinstance(value, Decimal):
        return format_number(value, 2)
    if isinstance(value, int):
        return format_number(value, 0)
    if isinstance(value, float):
        return format_number(value, 2)
    return to_persian_digits(value)


@register.filter(name="display_field")
def display_field(obj, name):
    from apps.records.registry import resolve_value

    return display_value(resolve_value(obj, name))


@register.simple_tag(takes_context=True)
def query_keep(context, **kwargs):
    """ساخت رشته پرس‌وجو با حفظ فیلترهای فعلی."""
    request = context.get("request")
    params = request.GET.copy() if request else QueryDict(mutable=True)
    for key, value in kwargs.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()


@register.simple_tag(takes_context=True)
def sort_url(context, field):
    request = context.get("request")
    params = request.GET.copy() if request else None
    if params is None:
        return "?"
    current = params.get("sort", "date")
    direction = params.get("dir", "desc")
    new_dir = "asc" if (current != field or direction == "desc") else "desc"
    params["sort"] = field
    params["dir"] = new_dir
    params.pop("page", None)
    return f"?{params.urlencode()}"


@register.filter(name="sort_icon")
def sort_icon(value, field):
    if not value or not isinstance(value, str):
        return ""
    parts = value.split(":")
    if len(parts) == 2 and parts[0] == field:
        arrow = "▲" if parts[1] == "asc" else "▼"
        return mark_safe(f'<span class="sort-indicator">{arrow}</span>')
    return ""


@register.simple_tag
def percent(part, total):
    try:
        part, total = float(part), float(total)
    except (TypeError, ValueError):
        return "۰٪"
    if total <= 0:
        return "۰٪"
    return to_persian_digits(f"{(part / total) * 100:.0f}%")
