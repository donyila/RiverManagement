"""ابزارهای تبدیل و قالب‌بندی تاریخ شمسی و اعداد فارسی."""
from __future__ import annotations

import re
from datetime import date, datetime

import jdatetime
from django import forms
from django.utils import timezone

PERSIAN_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
ARABIC_DIGITS = "٠١٢٣٤٥٦٧٨٩"
LATIN_DIGITS = "0123456789"

_DIGIT_MAP = {ord(p): ord(l) for p, l in zip(PERSIAN_DIGITS, LATIN_DIGITS)}
_DIGIT_MAP.update({ord(a): ord(l) for a, l in zip(ARABIC_DIGITS, LATIN_DIGITS)})

# نویسه‌های عربی/فارسی که باید یکسان‌سازی شوند
_CHAR_MAP = {
    "ي": "ی",
    "ك": "ک",
    "ۀ": "ه",
    "ة": "ه",
    "أ": "ا",
    "إ": "ا",
    "آ": "آ",
    "\u200c": " ",  # نیم‌فاصله
}


def normalize_digits(value: str) -> str:
    """تبدیل ارقام فارسی/عربی به ارقام لاتین."""
    return str(value).translate(_DIGIT_MAP)


def to_persian_digits(value) -> str:
    """تبدیل ارقام لاتین یک رشته به ارقام فارسی."""
    text = str(value)
    return text.translate({ord(l): ord(p) for p, l in zip(PERSIAN_DIGITS, LATIN_DIGITS)})


def normalize_persian_text(value: str) -> str:
    """یکسان‌سازی «ی/ك» عربی، نیم‌فاصله و فاصله‌های اضافی."""
    text = str(value or "")
    for src, dst in _CHAR_MAP.items():
        text = text.replace(src, dst)
    return re.sub(r"\s+", " ", text).strip()


def format_number(value, decimals: int = 0) -> str:
    """قالب‌بندی عدد با جداکننده هزارگان و ارقام فارسی."""
    if value in (None, ""):
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return to_persian_digits(value)
    if decimals and not float(number).is_integer():
        text = f"{number:,.{decimals}f}"
    else:
        text = f"{number:,.0f}" if float(number).is_integer() else f"{number:,.2f}"
    return to_persian_digits(text)


def to_jalali(value: date | datetime | None) -> jdatetime.date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        value = timezone.localtime(value).date() if timezone.is_aware(value) else value.date()
    return jdatetime.date.fromgregorian(date=value)


def jalali_str(value: date | datetime | None) -> str:
    """نمایش تاریخ میلادی به‌صورت «۱۴۰۳/۰۵/۱۲»."""
    jdate = to_jalali(value)
    if jdate is None:
        return "—"
    return to_persian_digits(jdate.strftime("%Y/%m/%d"))


def jalali_datetime_str(value: datetime | None) -> str:
    if value is None:
        return "—"
    jdate = to_jalali(value)
    local = timezone.localtime(value) if timezone.is_aware(value) else value
    return f"{to_persian_digits(jdate.strftime('%Y/%m/%d'))} - {to_persian_digits(local.strftime('%H:%M'))}"


def jalali_year(value: date | datetime | None) -> int | None:
    jdate = to_jalali(value)
    return jdate.year if jdate else None


def current_jalali_year() -> int:
    return to_jalali(timezone.localdate()).year


def parse_jalali(value, field_label: str = "تاریخ") -> date:
    """تبدیل رشته تاریخ شمسی به تاریخ میلادی؛ خطای اعتبارسنجی در صورت اشکال."""
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = normalize_digits(value or "").strip()
    text = text.replace("-", "/").replace(".", "/")
    text = re.sub(r"\s+", "", text)
    if not text:
        raise forms.ValidationError(f"{field_label} الزامی است.")
    match = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", text)
    if not match:
        raise forms.ValidationError(
            f"{field_label} باید به شکل سال/ماه/روز شمسی باشد؛ نمونه: ۱۴۰۳/۰۵/۱۲"
        )
    year, month, day = (int(part) for part in match.groups())
    try:
        jdate = jdatetime.date(year, month, day)
    except ValueError:
        raise forms.ValidationError(f"{field_label} معتبر نیست؛ روز یا ماه شمسی نامعتبر است.")
    return jdate.togregorian()


def jalali_year_bounds(year: int) -> tuple[date, date]:
    """بازه [آغاز، پایان) سال شمسی به تاریخ میلادی."""
    start = jdatetime.date(int(year), 1, 1).togregorian()
    end = jdatetime.date(int(year) + 1, 1, 1).togregorian()
    return start, end


def jalali_choices(years_back: int = 20) -> list[tuple[int, str]]:
    current = current_jalali_year()
    return [(year, to_persian_digits(year)) for year in range(current + 1, current - years_back, -1)]
