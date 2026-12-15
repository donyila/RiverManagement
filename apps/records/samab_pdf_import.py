"""استخراج اطلاعات گزارش ساماب از فایل PDF (کاملاً سمت سرور).

گزارش ساماب یک سربرگ دارد (تاریخ، شماره نظریه، نام متقاضی و کد اشتراک) و یک
جدول از وضعیت اراضی با پنج ردیف: کل اراضی، واقع در بستر سیلابی، واقع در حریم
کمی، واقع در حریم کیفی و خارج از بستر و حریم. مقادیر مساحت از ستون «مساحت
(هکتار)» خوانده می‌شوند.

برای مقاوم بودن نسبت به قالب و به‌هم‌ریختگی ترتیب متن در خروجی PDF:
- متن هر خط از روی کادر واقعی نویسه‌ها و به ترتیب راست‌به‌چپ بازسازی می‌شود؛
  ارقام و متن لاتین در جهت چپ‌به‌راست خودشان نگه داشته می‌شوند.
- جدول از روی کادر سلول‌ها (خطوط ترسیم‌شده PDF) و متن داخل هر سلول شناسایی
  می‌شود؛ اگر کادر سلول وجود نداشته باشد، از کلمه‌های ساخته‌شده از نویسه‌ها
  استفاده می‌شود.
- برچسب هر ردیف در متن سلول جست‌وجو می‌شود و مقدار مساحت از نزدیک‌ترین سلول
  سمت چپ همان ردیف خوانده می‌شود؛ بنابراین هیچ مختصات مطلقی Hardcode نشده است.

این ماژول هیچ تغییری در پایگاه داده ایجاد نمی‌کند و فقط داده ساختاریافته
برمی‌گرداند.
"""
from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from apps.core.constants import RIVER_NAMES
from apps.core.jalali import normalize_digits, normalize_persian_text

from .pdf_import import (
    MAX_PAGES,
    MSG_BROKEN,
    MSG_ENCRYPTED,
    MSG_NO_TEXT,
    PDF_HEADER,
    PdfImportError,
    _char_lines,
    _parse_date,
)

MSG_NO_TABLE = "عناوین جدول اراضی ساماب در فایل PDF شناسایی نشدند. قالب گزارش را بررسی کنید."
MSG_NO_AREA = "مقادیر جدول مساحت ساماب در فایل PDF استخراج نشدند."

# فیلدهای مساحت به ترتیب نمایش در فرم
AREA_FIELDS = (
    "total_area",
    "flood_plain_area",
    "quantitative_buffer_area",
    "qualitative_buffer_area",
    "outside_buffer_area",
)

# حالت‌های نوشتاری ممکن برای برچسب هر ردیف جدول (بدون فاصله و یکسان‌سازی‌شده)
AREA_LABELS = {
    "total_area": ("کلاراضی", "مساحتکل", "مساحتملک"),
    "flood_plain_area": ("واقعدربسترسیلابی", "بسترسیلابی"),
    "quantitative_buffer_area": ("واقعدرحریمکمی", "حریمکمی"),
    "qualitative_buffer_area": ("واقعدرحریمکیفی", "حریمکیفی"),
    "outside_buffer_area": ("خارجازبستروحریم", "خارجازبستروحریمطبیعی"),
}

_DATE_PATTERN = re.compile(
    r"تاریخ\s*[:：]?\s*"
    r"(\d{4}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{1,2}|\d{1,2}\s*[/\-.]\s*\d{1,2}\s*[/\-.]\s*\d{4})"
)
_OPINION_LABEL = re.compile(r"شماره\s*(?:نظریه)?\s*[:：]?\s*(\d+(?:\s*/\s*\d+)*)")
_SUBJECT = re.compile(
    r"(?:آقای?|خانم)(?:\s*/\s*(?:آقای?|خانم))?\s+"
    r"(?P<name>.+?)\s+با\s+(?:کد\s+)?اشتراک\s*:?\s*(?P<sub>\d+)"
)
_SUBJECT_COMPACT = re.compile(
    r"(?:آقای?|خانم)(?:/(?:آقای?|خانم))?(?P<name>.+?)با(?:کد)?اشتراک:?(?P<sub>\d+)"
)
_AREA_NUMBER = re.compile(r"^[+]?(?:\d+(?:\.\d+)?|\.\d+)$")
_LTR_CHAR = re.compile(r"[0-9A-Za-z./\-]")
_UNWANTED_AFTER_OPINION = re.compile(r"\s*(?:اشتراک|قطعه|پلاک|پرونده|تماس|تلفن|موبایل)")


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKC", value or "")
    return normalize_persian_text(text).strip()


def _key(value: str) -> str:
    """کلید مقایسه: بدون فاصله و نویسه‌های نمایشی."""
    text = _normalize(value)
    text = normalize_digits(text)
    return re.sub(r"[\s:؛،,.()（）\-_/]+", "", text)


def _strip_row_number(key: str) -> str:
    """حذف شماره ردیف چسبیده به ابتدا یا انتهای برچسب سلول."""
    return re.sub(r"^[0-9]+|[0-9]+$", "", key)


def _page_chars(page) -> list[dict]:
    """همه نویسه‌های صفحه با متن یکسان‌سازی‌شده و مختصات دقیق."""
    chars: list[dict] = []
    index = 0
    for block in page.get_text("rawdict")["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for char in span.get("chars", []):
                    text = unicodedata.normalize("NFKC", char.get("c", "") or "")
                    if not text.strip():
                        continue
                    chars.append({"char": text, "bbox": tuple(char["bbox"]), "index": index})
                    index += 1
    return chars


def _text_from_chars(chars: list[dict]) -> str:
    """بازسازی متن یک خط از نویسه‌ها به ترتیب راست‌به‌چپ.

    ران‌های ارقام و حروف لاتین (مثل تاریخ و عدد اعشاری) در جهت طبیعی
    چپ‌به‌راست خودشان برگردانده می‌شوند. فاصله بین کلمه‌ها از روی فاصله
    افقی کادر نویسه‌ها ساخته می‌شود.
    """
    if not chars:
        return ""
    height = max(max(char["bbox"][3] - char["bbox"][1], 1.0) for char in chars)
    threshold = height * 0.22
    ordered = sorted(chars, key=lambda item: item["bbox"][2], reverse=True)
    pieces: list[str] = []
    previous = None
    index = 0
    total = len(ordered)
    while index < total:
        char = ordered[index]
        if previous is not None:
            gap = previous["bbox"][0] - char["bbox"][2]
            if gap > threshold:
                pieces.append(" ")
        if _LTR_CHAR.fullmatch(char["char"]):
            run = [char]
            position = index + 1
            while position < total and _LTR_CHAR.fullmatch(ordered[position]["char"]):
                run.append(ordered[position])
                position += 1
            pieces.append("".join(item["char"] for item in reversed(run)))
            previous = run[-1]
            index = position
        else:
            pieces.append(char["char"])
            previous = char
            index += 1
    return _normalize("".join(pieces))


def _page_lines(chars: list[dict]) -> list[str]:
    """خطوط افقی صفحه به ترتیب عمودی."""
    lines: list[str] = []
    for line in _char_lines(chars):
        text = _text_from_chars(line)
        if text:
            lines.append(text)
    return lines


def _bbox_of(chars: list[dict]) -> tuple[float, float, float, float]:
    return (
        min(char["bbox"][0] for char in chars),
        min(char["bbox"][1] for char in chars),
        max(char["bbox"][2] for char in chars),
        max(char["bbox"][3] for char in chars),
    )


def _page_cells(page, chars: list[dict]) -> list[dict]:
    """سلول‌های جدول از روی کادرهای ترسیم‌شده در صفحه همراه متن داخل هر سلول."""
    rects = []
    for drawing in page.get_drawings():
        rect = drawing["rect"]
        if rect.width < 5 or rect.height < 5:
            continue
        if rect.width > page.rect.width * 0.9 or rect.height > page.rect.height * 0.9:
            continue
        duplicate = any(
            abs(rect.x0 - other.x0) < 0.6
            and abs(rect.y0 - other.y0) < 0.6
            and abs(rect.x1 - other.x1) < 0.6
            and abs(rect.y1 - other.y1) < 0.6
            for other in rects
        )
        if not duplicate:
            rects.append(rect)

    cells: list[dict] = []
    for rect in rects:
        inside = [
            char
            for char in chars
            if rect.x0 <= (char["bbox"][0] + char["bbox"][2]) / 2 <= rect.x1
            and rect.y0 <= (char["bbox"][1] + char["bbox"][3]) / 2 <= rect.y1
        ]
        text = _text_from_chars(inside)
        if text:
            cells.append({"rect": rect, "text": text})
    return cells


def _tokens_from_chars(chars: list[dict]) -> list[dict]:
    """کلمه‌های ساخته‌شده از نویسه‌ها (برای جدول‌های بدون کادر سلول)."""
    tokens: list[dict] = []
    for line in _char_lines(chars):
        ordered = sorted(line, key=lambda item: item["bbox"][2], reverse=True)
        current: list[dict] = []
        previous = None
        for char in ordered:
            height = max(char["bbox"][3] - char["bbox"][1], 1.0)
            if previous is not None and previous["bbox"][0] - char["bbox"][2] > height * 0.22:
                if current:
                    tokens.append({"chars": current, "bbox": _bbox_of(current)})
                    current = []
            current.append(char)
            previous = char
        if current:
            tokens.append({"chars": current, "bbox": _bbox_of(current)})
    return [
        {"text": _text_from_chars(token["chars"]), "bbox": token["bbox"]}
        for token in tokens
        if _text_from_chars(token["chars"])
    ]


def _parse_area(raw: str) -> str | None:
    """مقدار مساحت به‌صورت رشته عددی؛ صفر مقدار معتبر است و خالی برگردانده نمی‌شود."""
    text = _normalize(raw)
    text = normalize_digits(text)
    text = text.replace("٬", "").replace(",", "").replace("٫", ".").replace(" ", "")
    if not text:
        return None
    if not _AREA_NUMBER.fullmatch(text):
        return None
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    if number < 0:
        return None
    return format(number, "f")


def _nearest_left_value(
    label_rect, candidates: list[tuple[tuple[float, float, float, float], str]]
) -> str | None:
    """مقدار عددی نزدیک‌ترین خانه سمت چپ در همان ردیف عمودی."""
    label_height = max(label_rect[3] - label_rect[1], 1.0)
    best: tuple[float, str] | None = None
    for rect, text in candidates:
        overlap = min(label_rect[3], rect[3]) - max(label_rect[1], rect[1])
        cell_height = max(rect[3] - rect[1], 1.0)
        if overlap < min(label_height, cell_height) * 0.5:
            continue
        if rect[2] > label_rect[0] + 1.5:
            continue
        value = _parse_area(text)
        if value is None:
            continue
        gap = label_rect[0] - rect[2]
        if best is None or gap < best[0]:
            best = (gap, value)
    return best[1] if best else None


def _area_values(page, chars: list[dict]) -> tuple[dict[str, str], bool]:
    """مقادیر پنج ردیف جدول مساحت و نشانه یافتن دست‌کم یک برچسب."""
    values = {field: "" for field in AREA_FIELDS}
    found_label = False

    cells = _page_cells(page, chars)
    if cells:
        for field, aliases in AREA_LABELS.items():
            for cell in cells:
                if _strip_row_number(_key(cell["text"])) not in aliases:
                    continue
                found_label = True
                candidates = [
                    (other["rect"], other["text"])
                    for other in cells
                    if other is not cell
                ]
                value = _nearest_left_value(cell["rect"], candidates)
                if value is not None:
                    values[field] = value
                    break

    if not found_label:
        tokens = _tokens_from_chars(chars)
        for field, aliases in AREA_LABELS.items():
            for token in tokens:
                if _strip_row_number(_key(token["text"])) not in aliases:
                    continue
                found_label = True
                candidates = [
                    (other["bbox"], other["text"]) for other in tokens if other is not token
                ]
                value = _nearest_left_value(token["bbox"], candidates)
                if value is not None:
                    values[field] = value
                    break

    return values, found_label


def _take_labeled_value(lines: list[str], labels: tuple[str, ...]) -> str:
    """مقدار بعد از یک برچسب در خطوط؛ برچسب‌ها به ترتیب اولویت آزمایش می‌شوند."""
    for label in labels:
        pattern = re.compile(re.escape(label) + r"\s*[:：]?\s*(\d+(?:\s*/\s*\d+)*)")
        for line in lines:
            text = normalize_digits(line)
            match = pattern.search(text)
            if not match:
                continue
            if _UNWANTED_AFTER_OPINION.match(text[match.end():]):
                continue
            return re.sub(r"\s*/\s*", "/", match.group(1).strip())
    return ""


def _header_fields(lines: list[str]) -> dict[str, str]:
    date = ""
    opinion_no = ""
    applicant_name = ""
    subscription_no = ""

    for line in lines:
        text = normalize_digits(line)
        if not date:
            match = _DATE_PATTERN.search(text)
            if match:
                date = _parse_date(match.group(1))
        if not opinion_no:
            match = _OPINION_LABEL.search(text)
            if match and not _UNWANTED_AFTER_OPINION.match(text[match.end():]):
                opinion_no = re.sub(r"\s*/\s*", "/", match.group(1).strip())
        if not applicant_name or not subscription_no:
            match = _SUBJECT.search(text)
            if not match:
                compact = re.sub(r"\s+", "", text)
                match = _SUBJECT_COMPACT.search(compact)
            if match:
                if not applicant_name:
                    applicant_name = _normalize(match.group("name"))[:200]
                if not subscription_no:
                    subscription_no = normalize_digits(match.group("sub"))

    if not subscription_no:
        for line in lines:
            if "اشتراک" not in line:
                continue
            numbers = re.findall(r"\d+", normalize_digits(line))
            long_numbers = [number for number in numbers if len(number) >= 3]
            if long_numbers:
                subscription_no = long_numbers[0]
                break

    if not opinion_no:
        opinion_no = _take_labeled_value(lines, ("شماره نظریه", "شماره"))

    return {
        "date": date,
        "opinion_no": opinion_no[:100],
        "applicant_name": applicant_name,
        "subscription_no": subscription_no,
    }


def _find_river(lines: list[str]) -> str:
    text = _key(" ".join(lines))
    for name in RIVER_NAMES:
        if _key("رودخانه" + name) in text:
            return name
    for name in RIVER_NAMES:
        if _key(name) and _key(name) in text:
            return name
    return ""


def extract_samab_data(pdf_bytes: bytes) -> dict:
    """استخراج اطلاعات گزارش ساماب از فایل PDF.

    خروجی شامل تاریخ، شماره نظریه، نام متقاضی، کد اشتراک، نام رودخانه و پنج
    مقدار مساحت به‌صورت رشته است؛ مقدار صفر به‌صورت «0» برگردانده می‌شود.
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

        saw_text = False
        saw_labels = False
        data: dict[str, str] | None = None
        for index in range(min(document.page_count, MAX_PAGES)):
            page = document.load_page(index)
            chars = _page_chars(page)
            if not chars:
                continue
            saw_text = True
            lines = _page_lines(chars)
            areas, found_label = _area_values(page, chars)
            saw_labels = saw_labels or found_label
            if any(areas[field] for field in AREA_FIELDS):
                header = _header_fields(lines)
                data = {
                    "applicant_name": header["applicant_name"],
                    "date": header["date"],
                    "river": _find_river(lines),
                    "subscription_no": header["subscription_no"],
                    "opinion_no": header["opinion_no"],
                    **areas,
                }
                break

        if not saw_text:
            raise PdfImportError(MSG_NO_TEXT)
        if data is None:
            raise PdfImportError(MSG_NO_AREA if saw_labels else MSG_NO_TABLE)
    finally:
        document.close()

    return data


def samab_form_values(data: dict) -> dict:
    """تبدیل خروجی استخراج به مقادیر قابل درج در فیلدهای فرم ساماب.

    فیلدهای «کاربر ثبت‌کننده» و «بایگانی» عمداً برگردانده نمی‌شوند تا خالی بمانند.
    """
    from apps.core.constants import OTHER_VALUE, RIVER_NAMES

    river = (data.get("river") or "").strip()
    standard = river in RIVER_NAMES
    values = {
        "applicant_name": (data.get("applicant_name") or "")[:200],
        "date": data.get("date") or "",
        "river": river if standard else (OTHER_VALUE if river else ""),
        "river_other": "" if standard else river,
        "subscription_no": data.get("subscription_no") or "",
        "opinion_no": (data.get("opinion_no") or "")[:100],
    }
    for field in AREA_FIELDS:
        values[field] = data.get(field) or ""
    return values
