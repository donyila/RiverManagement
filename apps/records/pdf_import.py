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
_DATE_SEARCH = re.compile(r"\d{1,4}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{1,4}")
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


def _char_bbox(word: dict, index: int) -> tuple[float, float, float, float]:
    """مختصات تقریبی یک نویسه از کلمه؛ چیدمان فارسی راست‌به‌چپ است.

    نویسه اول متن منطقی در سمت راست کلمه قرار می‌گیرد.
    """
    x0, y0, x1, y1 = word["bbox"]
    chars = _key(word["text"])
    total = len(chars) or 1
    width = x1 - x0
    left = x1 - width * (index + 1) / total
    right = x1 - width * index / total
    return (left, y0, right, y1)


def _column_at_x(x: float, ranges: dict[str, tuple[float, float]]) -> str | None:
    """نام ستونی که نقطه افقی x در آن قرار دارد."""
    for field, (left, right) in ranges.items():
        if left <= x < right:
            return field
    return None


def _page_chars(page) -> list[dict]:
    """همه نویسه‌های صفحه با مختصات دقیق خودشان (وابسته به تقسیم‌بندی کلمه‌ها نیست)."""
    chars: list[dict] = []
    index = 0
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for char in span.get("chars", []):
                    text = char.get("c", "")
                    if not text or not text.strip():
                        continue
                    chars.append({"char": text, "bbox": tuple(char["bbox"]), "index": index})
                    index += 1
    return chars


def _char_lines(chars: list[dict]) -> list[list[dict]]:
    """گروه‌بندی نویسه‌ها در خطوط افقی بر اساس مرکز عمودی."""
    lines: list[list[dict]] = []
    for char in sorted(
        chars, key=lambda item: (round((item["bbox"][1] + item["bbox"][3]) / 2, 1), item["index"])
    ):
        center = (char["bbox"][1] + char["bbox"][3]) / 2
        if lines:
            last_center = sum((item["bbox"][1] + item["bbox"][3]) / 2 for item in lines[-1]) / len(
                lines[-1]
            )
            if abs(center - last_center) <= 3.0:
                lines[-1].append(char)
                continue
        lines.append([char])
    return lines


def _header_row_from_chars(chars: list[dict]) -> list[tuple[str, tuple[float, float, float, float]]] | None:
    """لایه سوم تشخیص عنوان‌ها: از روی نویسه‌های واقعی صفحه.

    ترتیب منطقی هر خط با چیدن نویسه‌ها از راست به چپ ساخته می‌شود؛ پس تقسیم
    کلمه‌ها یا جابه‌جایی چند نویسه در استخراج متن اهمیتی ندارد. مختصات هر عنوان
    از کادر واقعی نویسه‌های همان عنوان می‌آید.
    """
    for line in _char_lines(chars):
        ordered = sorted(line, key=lambda item: item["bbox"][2], reverse=True)
        pieces: list[str] = []
        used: list[dict] = []
        for char in ordered:
            key = normalize_persian_text(char["char"])
            key = re.sub(r"\s+", "", key)
            if not key:
                continue
            pieces.append(key)
            used.append(char)
        text = "".join(pieces)
        if not text:
            continue

        row: dict[str, tuple[float, float, float, float]] = {}
        taken: list[tuple[int, int]] = []
        for field, aliases in COLUMN_ALIASES.items():
            for alias in sorted(aliases, key=lambda value: -len(_key(value))):
                alias_key = _key(alias)
                if not alias_key:
                    continue
                start = text.find(alias_key)
                while start >= 0 and any(
                    start < end and start + len(alias_key) > begin for begin, end in taken
                ):
                    start = text.find(alias_key, start + 1)
                if start < 0:
                    continue
                end = start + len(alias_key)
                boxes = [char["bbox"] for char in used[start:end]]
                row[field] = (
                    min(box[0] for box in boxes),
                    min(box[1] for box in boxes),
                    max(box[2] for box in boxes),
                    max(box[3] for box in boxes),
                )
                taken.append((start, end))
                break

        if len(row) != len(FIELD_LABELS):
            continue
        centers = sorted((bbox[0] + bbox[2]) / 2 for bbox in row.values())
        if any(right - left < 2.0 for left, right in zip(centers, centers[1:])):
            continue
        return [(field, row[field]) for field in FIELD_LABELS]
    return None


def _line_logical_stream(line: list[dict]) -> tuple[str, list[tuple[dict, int]]]:
    """متن خط به ترتیب منطقی (راست‌به‌چپ) بدون فاصله، همراه مبدأ هر نویسه."""
    ordered = [
        word for word in sorted(line, key=lambda item: item["bbox"][2], reverse=True) if _key(word["text"])
    ]
    chars: list[str] = []
    owner: list[tuple[dict, int]] = []
    for word in ordered:
        for index, char in enumerate(_key(word["text"])):
            chars.append(char)
            owner.append((word, index))
    return "".join(chars), owner


def _header_row_from_line(line: list[dict]) -> list[tuple[str, tuple[float, float, float, float]]] | None:
    """لایه دوم تشخیص عنوان‌ها: تطبیق در سطح نویسه.

    اگر عنوان‌های جدول در استخراج متن به هم چسبیده باشند (بدون فاصله)، تطبیق
    کلمه‌به‌کلمه شکست می‌خورد؛ این تابع متن خط را بدون فاصله می‌سازد و عنوان
    هر ستون را در آن جست‌وجو می‌کند. مختصات هر عنوان از بازه نویسه‌های آن در
    کلمه‌های واقعی صفحه به دست می‌آید.
    """
    text, owner = _line_logical_stream(line)
    if not text:
        return None

    row: dict[str, tuple[float, float, float, float]] = {}
    for field, aliases in COLUMN_ALIASES.items():
        for alias in sorted(aliases, key=lambda value: -len(_key(value))):
            alias_key = _key(alias)
            if not alias_key:
                continue
            start = text.find(alias_key)
            if start < 0:
                continue
            end = start + len(alias_key)
            first_word, first_index = owner[start]
            last_word, last_index = owner[end - 1]
            first_bbox = _char_bbox(first_word, first_index)
            last_bbox = _char_bbox(last_word, last_index)
            involved = [word for word, _index in owner[start:end]]
            row[field] = (
                min(first_bbox[0], last_bbox[0]),
                min(word["bbox"][1] for word in involved),
                max(first_bbox[2], last_bbox[2]),
                max(word["bbox"][3] for word in involved),
            )
            break

    if len(row) != len(FIELD_LABELS):
        return None

    centers = sorted((bbox[0] + bbox[2]) / 2 for bbox in row.values())
    if any(right - left < 2.0 for left, right in zip(centers, centers[1:])):
        return None
    return [(field, row[field]) for field in FIELD_LABELS]


def _row_from_word_matches(
    matches: list[tuple[str, tuple[float, float, float, float]]],
) -> list[tuple[str, tuple[float, float, float, float]]] | None:
    """ساخت ردیف عنوان از تطبیق‌های کلمه‌به‌کلمه در یک خط افقی."""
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


def _find_headers(
    words: list[dict], chars: list[dict] | None = None
) -> list[tuple[str, tuple[float, float, float, float]]] | None:
    """یافتن ردیف عنوان پنج ستون و محدوده هر عنوان.

    ابتدا تطبیق کلمه‌به‌کلمه آزمایش می‌شود؛ اگر عنوان‌ها در استخراج متن به هم
    چسبیده باشند، تطبیق نویسه‌به‌نویسه انجام می‌شود.
    """
    matches: list[tuple[str, tuple[float, float, float, float]]] = []
    lines = _line_words(words)
    for line in lines:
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
    result = _row_from_word_matches(matches)
    if result:
        return result

    # لایه دوم: عنوان‌ها ممکن است در استخراج متن به هم چسبیده باشند
    for line in lines:
        row = _header_row_from_line(line)
        if row:
            return row

    # لایه سوم: تقسیم کلمه‌ها در استخراج متن معیوب است؛ از نویسه‌های واقعی
    if chars:
        row = _header_row_from_chars(chars)
        if row:
            return row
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
    left_edge = min(left for left, _right in ranges.values())
    right_edge = max(right for _left, right in ranges.values())
    candidates = [
        word
        for word in words
        if word["bbox"][1] >= header_bottom - 2
        and word["bbox"][2] > left_edge
        and word["bbox"][0] < right_edge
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


def _forced_columns(text: str) -> dict[int, str]:
    """نویسه‌هایی که ستونشان از روی محتوا قطعی است (تاریخ و نام رودخانه).

    وقتی سلول‌ها در استخراج متن به هم چسبیده‌اند، تقسیم هندسی برای ارقام تاریخ
    دقیق نیست؛ تاریخ با الگوی خودش و رودخانه با نام‌های شناخته‌شده پیدا می‌شوند.
    """
    forced: dict[int, str] = {}
    search_text = normalize_digits(text)
    match = _DATE_SEARCH.search(search_text)
    start = 0
    if match:
        for index in range(match.start(), match.end()):
            forced[index] = "date"
        start = match.end()

    tail = search_text[start:]
    for name in RIVER_NAMES:
        name_key = _key(name)
        if not name_key:
            continue
        position = tail.find(name_key)
        if position < 0:
            continue
        for index in range(start + position, start + position + len(name_key)):
            forced[index] = "river"
        break
    return forced


def _word_single_column(
    word: dict, ranges: dict[str, tuple[float, float]]
) -> str | None:
    """ستون قطعی کلمه‌ای که با حاشیه اطمینان کاملاً در یک ستون است."""
    x0, _y0, x1, _y1 = word["bbox"]
    tolerance = (x1 - x0) * 0.25
    spanned = [
        name
        for name, (left, right) in ranges.items()
        if x0 < right - tolerance and x1 > left + tolerance
    ]
    if len(spanned) <= 1:
        return _column_at_x((x0 + x1) / 2, ranges)
    return None


def _row_fragments(
    row: list[dict], ranges: dict[str, tuple[float, float]]
) -> dict[str, list[str]]:
    """قطعه‌های متنی هر ستون در یک خط.

    اگر چند سلول در استخراج متن به هم چسبیده باشند، متن خط به ترتیب منطقی
    (راست‌به‌چپ) نویسه‌به‌نویسه بین ستون‌ها تقسیم می‌شود؛ بنابراین مقدار هیچ
    ستونی حذف نمی‌شود.
    """
    text, owner = _line_logical_stream(row)
    fragments: dict[str, list[str]] = {field: [] for field in ranges}
    if not text:
        return fragments

    forced = _forced_columns(text)
    shortcuts = {
        id(word): _word_single_column(word, ranges)
        for word in row
        if _key(word["text"])
    }

    current: str | None = None
    buffer: list[str] = []
    last_word_id: int | None = None
    for index, char in enumerate(text):
        word, word_index = owner[index]
        if id(word) != last_word_id:
            if buffer and current is not None:
                fragments[current].append("".join(buffer))
            buffer = []
            last_word_id = id(word)
        field = forced.get(index) or shortcuts.get(id(word))
        if field is None:
            x0, _y0, x1, _y1 = word["bbox"]
            total = len(_key(word["text"])) or 1
            center = x1 - (x1 - x0) * (word_index + 0.5) / total
            field = _column_at_x(center, ranges)
        if field != current:
            if buffer and current is not None:
                fragments[current].append("".join(buffer))
            buffer = []
            current = field
        if field is not None:
            buffer.append(char)
    if buffer and current is not None:
        fragments[current].append("".join(buffer))
    return fragments


def _rows_column_lines(
    rows: list[list[dict]], ranges: dict[str, tuple[float, float]]
) -> dict[str, list[str]]:
    """متن هر ستون به تفکیک خطوط؛ مقادیر چندخطی سلول‌ها حفظ می‌شوند."""
    lines: dict[str, list[str]] = {field: [] for field in ranges}
    for row in rows:
        for field, parts in _row_fragments(row, ranges).items():
            text = _clean(" ".join(parts))
            if text:
                lines[field].append(text)
    return lines


def _cell_items(
    rows: list[list[dict]], field: str, ranges: dict[str, tuple[float, float]]
) -> list[str]:
    """مقادیر یک ستون به ترتیب سطرها؛ هر سطر ممکن است چند مقدار داشته باشد."""
    items: list[str] = []
    for line in _rows_column_lines(rows, ranges)[field]:
        for part in _SPLIT_ITEMS.split(line):
            part = _clean(part)
            if part and part not in items:
                items.append(part)
    return items


def _cell_text(rows: list[list[dict]], field: str, ranges: dict[str, tuple[float, float]]) -> str:
    return " ".join(_rows_column_lines(rows, ranges)[field])


def _table_plain_text(rows: list[list[dict]]) -> str:
    """متن کل ناحیه جدول به ترتیب منطقی و بدون فاصله (برای بازیابی‌های اطمینانی)."""
    parts = []
    for row in rows:
        text, _owner = _line_logical_stream(row)
        if text:
            parts.append(text)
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
            candidate_chars = _page_chars(candidate_page) if candidate_words else []
            candidate_headers = _find_headers(candidate_words, candidate_chars)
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

        # بازیابی اطمینانی: اگر مرز ستون‌ها در اثر چسبیدن متن دقیق نبود
        table_text = _table_plain_text(rows)
        if not data["date"]:
            data["date"] = _parse_date(table_text)
        if data["river"] not in RIVER_NAMES:
            table_key = _key(table_text)
            for name in RIVER_NAMES:
                name_key = _key(name)
                if name_key and name_key in table_key:
                    data["river"] = name
                    break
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
