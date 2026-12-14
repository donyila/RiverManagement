"""استخراج اطلاعات جدول بازدید از فایل PDF گزارش (کاملاً سمت سرور).

جدول گزارش بازدید پنج ستون دارد: محل بازدید، تاریخ، رودخانه، کارشناس بازدید
کننده و راننده. برای مقاوم بودن نسبت به قالب، محدوده هر ستون از موقعیت افقی
عنوان‌های جدول به دست می‌آید و هر کلمه بر اساس مختصات خودش به ستون مربوط
نسبت داده می‌شود؛ بنابراین چندخطی بودن سلول‌ها، چسبیدن ستون‌ها در استخراج متن
و تغییر طول نوشته‌ها مشکلی ایجاد نمی‌کند.

این ماژول هیچ تغییری در پایگاه داده ایجاد نمی‌کند و فقط داده ساختاریافته
برمی‌گرداند.
"""
from __future__ import annotations

import re
import statistics
import unicodedata

from apps.core.constants import RIVER_NAMES
from apps.core.jalali import normalize_digits, normalize_persian_text

MAX_PAGES = 3
PDF_HEADER = b"%PDF"

# پیام‌های فارسی خطا؛ متن قابل فهم برای کاربر نهایی
MSG_ENCRYPTED = "فایل PDF دارای رمز عبور است و قابل خواندن نیست. لطفاً نسخه بدون رمز را بارگذاری کنید."
MSG_BROKEN = "فایل PDF خراب یا غیرقابل خواندن است."
MSG_NO_TEXT = "این فایل PDF متن قابل استخراج ندارد؛ به نظر می‌رسد تصویری یا اسکن‌شده است."
MSG_NO_TABLE = "عناوین جدول بازدید در فایل PDF شناسایی نشدند. قالب گزارش را بررسی کنید."
MSG_NO_FIELD = "اطلاعات این ستون‌ها از فایل PDF استخراج نشد: {fields}"

FIELD_LABELS = {
    "place": "محل بازدید",
    "date": "تاریخ",
    "river": "رودخانه",
    "inspector": "کارشناس بازدید کننده",
    "driver": "راننده",
}

# حالت‌های نوشتاری ممکن برای عنوان هر ستون (پس از یکسان‌سازی)
COLUMN_ALIASES = {
    "place": ("محل بازدید", "محل بازدیدها"),
    "date": ("تاریخ بازدید", "تاریخ"),
    "river": ("نام رودخانه", "رودخانه"),
    "inspector": (
        "کارشناس بازدید کننده",
        "کارشناس بازدیدکننده",
        "کارشناسان بازدید کننده",
        "کارشناسان بازدیدکننده",
    ),
    "driver": ("نام راننده", "راننده"),
}

_SPLIT_ITEMS = re.compile(r"[،,؛;]+")
_DATE_YMD = re.compile(r"(\d{4})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{1,2})")
_DATE_DMY = re.compile(r"(\d{1,2})\s*[/\-.]\s*(\d{1,2})\s*[/\-.]\s*(\d{4})")


class PdfImportError(Exception):
    """خطای قابل نمایش به کاربر در جریان استخراج اطلاعات از PDF."""


def _clean(value: str) -> str:
    """یکسان‌سازی متن فارسی: حذف نویسه‌های نمایشی، نیم‌فاصله و فاصله‌های اضافی."""
    text = unicodedata.normalize("NFKC", value or "")
    text = normalize_persian_text(text)
    return text.strip(" :؛،,.\t\r\n")


def _key(value: str) -> str:
    """کلید مقایسه عنوان‌ها؛ بدون فاصله و نویسه‌های اضافی."""
    return re.sub(r"\s+", "", _clean(value))


def _page_words(page) -> list[dict]:
    """همه کلمات صفحه همراه مختصات و ترتیب ظهور."""
    words: list[dict] = []
    for index, raw in enumerate(page.get_text("words")):
        x0, y0, x1, y1, text = raw[0], raw[1], raw[2], raw[3], raw[4]
        if not (text or "").strip():
            continue
        words.append({"text": text, "bbox": (x0, y0, x1, y1), "index": index})
    return words


def _line_words(words: list[dict]) -> list[list[dict]]:
    """گروه‌بندی کلمات در خطوط افقی بر اساس موقعیت عمودی."""
    lines: list[list[dict]] = []
    for word in sorted(words, key=lambda item: (round(item["bbox"][1], 1), item["index"])):
        if lines:
            center = (word["bbox"][1] + word["bbox"][3]) / 2
            last = lines[-1]
            last_center = sum((item["bbox"][1] + item["bbox"][3]) / 2 for item in last) / len(last)
            if abs(center - last_center) <= 3.0:
                last.append(word)
                continue
        lines.append([word])
    return lines


def _find_headers(words: list[dict]) -> list[tuple[str, tuple[float, float, float, float]]] | None:
    """یافتن ردیف عنوان پنج ستون و محدوده هر عنوان.

    جست‌وجو در سطح کلمه انجام می‌شود تا چسبیدن سلول‌های عنوان در استخراج متن
    مشکلی ایجاد نکند؛ عنوان‌ها باید در یک ردیف افقی باشند.
    """
    matches: list[tuple[str, tuple[float, float, float, float]]] = []
    for line in _line_words(words):
        ordered = sorted(line, key=lambda item: item["index"])
        for field, aliases in COLUMN_ALIASES.items():
            for alias in sorted(aliases, key=lambda value: -len(value.split())):
                parts = alias.split()
                for start in range(len(ordered) - len(parts) + 1):
                    window = ordered[start : start + len(parts)]
                    if "".join(_key(item["text"]) for item in window) != _key(alias):
                        continue
                    bbox = (
                        min(item["bbox"][0] for item in window),
                        min(item["bbox"][1] for item in window),
                        max(item["bbox"][2] for item in window),
                        max(item["bbox"][3] for item in window),
                    )
                    matches.append((field, bbox))
                    break
    if not matches:
        return None

    anchors = {field: [] for field in FIELD_LABELS}
    for field, bbox in matches:
        anchors[field].append(bbox)
    anchor_field = max(anchors, key=lambda name: len(anchors[name]))
    for anchor in anchors[anchor_field]:
        anchor_top = anchor[1]
        row: dict[str, tuple[float, float, float, float]] = {}
        for field, boxes in anchors.items():
            for bbox in boxes:
                if abs(bbox[1] - anchor_top) <= 4.0:
                    row[field] = bbox
                    break
        if len(row) == len(FIELD_LABELS):
            return [(field, row[field]) for field in FIELD_LABELS]
    return None


def _column_ranges(
    headers: list[tuple[str, tuple[float, float, float, float]]], page_width: float
) -> dict[str, tuple[float, float]]:
    """محدوده افقی هر ستون از موقعیت عنوان‌ها (نیمه فاصله بین عنوان‌های مجاور)."""
    ordered = sorted(headers, key=lambda item: item[1][0])
    centers = [(bbox[0] + bbox[2]) / 2 for _field, bbox in ordered]
    ranges: dict[str, tuple[float, float]] = {}
    for index, (field, _bbox) in enumerate(ordered):
        left = 0.0 if index == 0 else (centers[index - 1] + centers[index]) / 2
        right = page_width if index == len(ordered) - 1 else (centers[index] + centers[index + 1]) / 2
        ranges[field] = (left, right)
    return ranges


def _column_of(word: dict, ranges: dict[str, tuple[float, float]]) -> str | None:
    center = (word["bbox"][0] + word["bbox"][2]) / 2
    for field, (left, right) in ranges.items():
        if left <= center < right:
            return field
    return None


def _table_rows(
    words: list[dict], header_bottom: float, ranges: dict[str, tuple[float, float]], line_height: float
) -> list[list[dict]]:
    """ردیف‌های ناحیه جدول؛ پس از فاصله عمودی بزرگ (متن گزارش) جدول تمام می‌شود."""
    candidates = [
        word for word in words if word["bbox"][1] >= header_bottom - 2 and _column_of(word, ranges)
    ]
    rows: list[list[dict]] = []
    for word in sorted(candidates, key=lambda item: (round((item["bbox"][1] + item["bbox"][3]) / 2, 1), item["index"])):
        center = (word["bbox"][1] + word["bbox"][3]) / 2
        if rows:
            last = rows[-1]
            last_center = sum((item["bbox"][1] + item["bbox"][3]) / 2 for item in last) / len(last)
            if abs(center - last_center) <= max(line_height * 0.6, 4.0):
                last.append(word)
                continue
        rows.append([word])
    if not rows:
        return []

    gaps = []
    previous_bottom = header_bottom
    for row in rows[:6]:
        top = min(item["bbox"][1] for item in row)
        gap = top - previous_bottom
        if gap > 1:
            gaps.append(gap)
        previous_bottom = max(item["bbox"][3] for item in row)
    typical = statistics.median(gaps) if gaps else line_height
    limit = max(typical * 1.9, line_height * 1.8)

    kept: list[list[dict]] = []
    previous_bottom = header_bottom
    for row in rows:
        top = min(item["bbox"][1] for item in row)
        if kept and top - previous_bottom > limit:
            break
        kept.append(row)
        previous_bottom = max(item["bbox"][3] for item in row)
    return kept


def _cell_items(rows: list[list[dict]], field: str, ranges: dict[str, tuple[float, float]]) -> list[str]:
    """مقادیر یک ستون به ترتیب سطرها؛ هر سطر ممکن است چند مقدار داشته باشد."""
    items: list[str] = []
    for row in rows:
        cell_words = [word for word in row if _column_of(word, ranges) == field]
        if not cell_words:
            continue
        text = " ".join(word["text"] for word in sorted(cell_words, key=lambda item: item["index"]))
        for part in _SPLIT_ITEMS.split(text):
            part = _clean(part)
            if part and part not in items:
                items.append(part)
    return items


def _cell_text(rows: list[list[dict]], field: str, ranges: dict[str, tuple[float, float]]) -> str:
    parts = _cell_items(rows, field, ranges)
    return " ".join(parts)


def _parse_date(raw: str) -> str:
    """تاریخ شمسی به قالب YYYY/MM/DD؛ ترتیب ارقام در استخراج ممکن است معکوس باشد."""
    text = normalize_digits(raw or "")
    match = _DATE_YMD.search(text)
    if match:
        year, month, day = match.groups()
    else:
        match = _DATE_DMY.search(text)
        if not match:
            return ""
        day, month, year = match.groups()
    year_i, month_i, day_i = int(year), int(month), int(day)
    if not 1 <= month_i <= 12 or not 1 <= day_i <= 31:
        return ""
    return f"{year_i:04d}/{month_i:02d}/{day_i:02d}"


def extract_visit_data(pdf_bytes: bytes) -> dict:
    """استخراج اطلاعات جدول بازدید از فایل PDF.

    خروجی: ``{"place": [...], "date": "1405/09/20", "river": "...",
    "inspector": [...], "driver": "..."}``
    """
    import fitz

    if not pdf_bytes or not pdf_bytes.startswith(PDF_HEADER):
        raise PdfImportError("فایل انتخاب‌شده یک PDF معتبر نیست.")

    try:
        document = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:  # فایل خراب یا با ساختار نامعتبر
        raise PdfImportError(MSG_BROKEN) from exc

    try:
        if document.needs_pass or document.is_encrypted:
            raise PdfImportError(MSG_ENCRYPTED)
        if document.page_count == 0:
            raise PdfImportError(MSG_BROKEN)

        headers = None
        page = None
        words: list[dict] = []
        for index in range(min(document.page_count, MAX_PAGES)):
            candidate_page = document.load_page(index)
            candidate_words = _page_words(candidate_page)
            if candidate_words and page is None:
                page, words = candidate_page, candidate_words
            candidate_headers = _find_headers(candidate_words)
            if candidate_headers:
                headers = candidate_headers
                page, words = candidate_page, candidate_words
                break
        if page is None or not words:
            raise PdfImportError(MSG_NO_TEXT)
        if not headers:
            raise PdfImportError(MSG_NO_TABLE)

        ranges = _column_ranges(headers, page.rect.width)
        header_bottom = max(bbox[3] for _field, bbox in headers)
        heights = [bbox[3] - bbox[1] for _field, bbox in headers if bbox[3] > bbox[1]]
        line_height = statistics.median(heights) if heights else 12.0
        rows = _table_rows(words, header_bottom, ranges, line_height)
        if not rows:
            raise PdfImportError(MSG_NO_TABLE)

        data = {
            "place": _cell_items(rows, "place", ranges),
            "date": _parse_date(_cell_text(rows, "date", ranges)),
            "river": _clean(_cell_text(rows, "river", ranges)),
            "inspector": _cell_items(rows, "inspector", ranges),
            "driver": _clean(_cell_text(rows, "driver", ranges)),
        }
    finally:
        document.close()

    missing = [
        FIELD_LABELS[field]
        for field in ("place", "date", "river", "inspector", "driver")
        if not data[field]
    ]
    if missing:
        raise PdfImportError(MSG_NO_FIELD.format(fields="، ".join(missing)))
    if data["river"] not in RIVER_NAMES:
        data["river"] = _clean(data["river"])
    return data
