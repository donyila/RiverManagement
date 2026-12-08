"""خروجی اکسل (XLSX) گزارش‌ها با پشتیبانی کامل از متن فارسی و راست‌چین."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass

from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from apps.core.jalali import jalali_datetime_str, normalize_digits, to_jalali

from .models import utm_text
from .registry import SECTIONS

# ستون‌های مختصات UTM: متن بدون جداکننده با تعداد ارقام ثابت
UTM_KINDS = {"utm_x": 6, "utm_y": 7}

HEADER_FILL = PatternFill("solid", fgColor="1F4E5A")
HEADER_FONT = Font(name="Vazirmatn", bold=True, color="FFFFFF", size=11)
BODY_FONT = Font(name="Vazirmatn", size=10)
THIN = Side(style="thin", color="C9D6DB")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


@dataclass
class ExportSheet:
    title: str
    section: dict
    records: list


def _clean_sheet_title(title: str) -> str:
    title = re.sub(r"[\[\]:*?/\\]", " ", title)
    return title[:31] or "گزارش"


def _display_value(record, attr: str, kind: str):
    if attr == "row_number":
        return getattr(record, "_row_number", None)
    if kind in UTM_KINDS:
        return utm_text(getattr(record, attr, None), UTM_KINDS[kind])
    if attr == "persian_date":
        value = record.date
        return to_jalali(value).strftime("%Y/%m/%d") if value else ""
    value = getattr(record, attr, "")
    if callable(value):
        value = value()
    if value is None:
        # مساحت‌های خالی در اکسل به‌صورت سلول خالی (بدون مقدار) باقی می‌مانند
        return None if kind == "area" else ""
    if kind in {"number", "area", "raw_number"}:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return str(value)
        if kind in {"number", "raw_number"} and float(number).is_integer():
            return int(number)
        return number
    return str(value)


def _write_section_sheet(workbook: Workbook, sheet: ExportSheet, sequence_start: int = 1) -> None:
    worksheet = workbook.create_sheet(_clean_sheet_title(sheet.title))
    worksheet.sheet_view.rightToLeft = True
    columns = sheet.section["export_columns"]

    for column_index, (header, _attr, _kind) in enumerate(columns, start=1):
        cell = worksheet.cell(row=1, column=column_index, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    worksheet.row_dimensions[1].height = 26

    row_index = 1
    for offset, record in enumerate(sheet.records):
        row_index = offset + 2
        record._row_number = sequence_start + offset
        for column_index, (_header, attr, kind) in enumerate(columns, start=1):
            value = _display_value(record, attr, kind)
            cell = worksheet.cell(row=row_index, column=column_index, value=value)
            cell.font = BODY_FONT
            cell.border = BORDER
            horizontal = "center" if kind in {"number", "raw_number"} or kind in UTM_KINDS else "right"
            cell.alignment = Alignment(horizontal=horizontal, vertical="center", wrap_text=True)
            if kind in UTM_KINDS:
                # قالب متنی تا اکسل مختصات را با جداکننده یا اعشار قالب‌بندی نکند
                cell.number_format = "@"
            elif kind == "raw_number":
                # شماره اشتراک: عدد صحیح بدون جداکننده هزارگان و بدون اعشار
                cell.number_format = "0"
            elif kind == "number":
                cell.number_format = "#,##0"
            elif kind == "area":
                cell.number_format = "#,##0.00"

    last_column = get_column_letter(len(columns))
    worksheet.freeze_panes = "A2"
    worksheet.auto_filter.ref = f"A1:{last_column}{max(row_index, 1)}"

    for column_index, (header, _attr, _kind) in enumerate(columns, start=1):
        longest = len(str(header))
        for row in range(2, row_index + 1):
            cell_value = worksheet.cell(row=row, column=column_index).value
            longest = max(longest, len(str(cell_value)) if cell_value is not None else 0)
        worksheet.column_dimensions[get_column_letter(column_index)].width = min(45, max(10, longest + 4))


def _write_summary_sheet(workbook: Workbook, sheets: list[ExportSheet], filters: dict, user) -> None:
    worksheet = workbook.create_sheet(_clean_sheet_title("خلاصه گزارش"), 0)
    worksheet.sheet_view.rightToLeft = True
    rows = [
        ("عنوان گزارش", "گزارش سوابق حریم‌بانی رودخانه‌ها"),
        ("تاریخ تهیه گزارش", jalali_datetime_str(timezone.now())),
        ("تهیه‌کننده", getattr(user, "display_name", "") or ""),
        ("تعداد بخش‌های گزارش", len(sheets)),
        ("مجموع رکوردها", sum(len(sheet.records) for sheet in sheets)),
    ]
    if filters.get("year"):
        rows.append(("سال شمسی", filters["year"]))
    if filters.get("river"):
        rows.append(("رودخانه", filters["river"]))
    if filters.get("region"):
        rows.append(("منطقه – روستا", filters["region"]))
    if filters.get("violation_type"):
        rows.append(("نوع تخلف", filters["violation_type"]))
    if filters.get("creator"):
        rows.append(("کاربر ثبت کننده", filters["creator"]))
    for sheet in sheets:
        rows.append((f"تعداد {sheet.section['title']}", len(sheet.records)))

    for index, (label, value) in enumerate(rows, start=1):
        label_cell = worksheet.cell(row=index, column=1, value=label)
        label_cell.font = Font(name="Vazirmatn", bold=True, size=10, color="1F4E5A")
        label_cell.alignment = Alignment(horizontal="right", vertical="center")
        label_cell.border = BORDER
        value_cell = worksheet.cell(row=index, column=2, value=value)
        value_cell.font = BODY_FONT
        value_cell.alignment = Alignment(horizontal="right", vertical="center")
        value_cell.border = BORDER
    worksheet.column_dimensions["A"].width = 28
    worksheet.column_dimensions["B"].width = 45


def build_workbook(sheets: list[ExportSheet], filters: dict | None = None, user=None) -> bytes:
    workbook = Workbook()
    workbook.remove(workbook.active)
    filters = filters or {}
    for sheet in sheets:
        _write_section_sheet(workbook, sheet)
    if not sheets:
        empty = workbook.create_sheet("گزارش")
        empty.sheet_view.rightToLeft = True
        empty["A1"] = "رکوردی مطابق فیلترهای انتخاب‌شده یافت نشد."
        empty["A1"].font = BODY_FONT
    if len(sheets) > 1:
        _write_summary_sheet(workbook, sheets, filters, user)
    workbook.properties.title = "گزارش سوابق حریم‌بانی"
    workbook.properties.creator = getattr(user, "display_name", "") or "سامانه حریم‌بانی"
    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return buffer.getvalue()


def export_filename(prefix: str = "report") -> str:
    jdate = to_jalali(timezone.localdate())
    return f"{prefix}-{normalize_digits(jdate.strftime('%Y%m%d'))}-{timezone.now():%H%M}.xlsx"


def build_section_workbook(section_key: str, queryset, user=None, filters=None) -> bytes:
    """گزارش مستقل یک بخش."""
    section = SECTIONS[section_key]
    records = list(queryset)
    sheets = [ExportSheet(title=section["title"], section=section, records=records)]
    return build_workbook(sheets, filters or {}, user)
