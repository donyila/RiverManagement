"""خروجی کامل و ساختاریافته پرونده شخص به‌صورت فایل ZIP.

ساختار ZIP:
- اخطاریه ها/ ، استعلامات/ ، ساماب/ ، اقدامات قضایی/ ، آزادسازی/ (فقط بخش‌های دارای سابقه)
  - فایل Excel همه رکوردهای شخص در آن بخش + پیوست‌های همان رکوردها
- تصاویر/ (فقط در صورت وجود مجموعه تصاویر شخص)
  - پوشه هر مجموعه با نام توضیحات کلی (یا «نام شخص شماره») شامل تصاویر اصلی و «اطلاعات مجموعه.xlsx»
- گزارش خروجی.txt (فقط در صورت وجود فایل پیوست مفقود)
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
import zipfile
from urllib.parse import quote

from django.contrib.contenttypes.models import ContentType
from django.http import FileResponse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font

from apps.core.jalali import jalali_str, to_persian_digits

from .exports import BODY_FONT, BORDER, HEADER_FILL, HEADER_FONT, build_section_workbook
from .images import safe_zip_filename
from .models import (
    PERSON_FILE_CATEGORY_AUTOCAD,
    PERSON_FILE_CATEGORY_DOCUMENTS,
    PERSON_FILE_CATEGORY_GOOGLE_EARTH,
    Attachment,
    PhotoSet,
)
from .persons import PERSON_SOURCES, records_for_person

# (کلید بخش، نام پوشه در ZIP، پیشوند نام فایل پیوست، عنوان اکسل)
ARCHIVE_SECTIONS = [
    ("announcement", "اخطاریه ها", "اخطاریه"),
    ("inquiry", "استعلامات", "استعلام"),
    ("samab", "ساماب", "ساماب"),
    ("judicial", "اقدامات قضایی", "قضایی"),
    ("release", "آزادسازی", "آزادسازی"),
]
IMAGES_FOLDER = "تصاویر"
PHOTO_SET_META_FILE = "اطلاعات مجموعه.xlsx"
REPORT_FILE = "گزارش خروجی.txt"
CHUNK_SIZE = 256 * 1024

# (کلید دسته، نام پوشه در ZIP، نام خودکار فایل بدون توضیح)
PERSON_FILE_ARCHIVE_SPECS = [
    (PERSON_FILE_CATEGORY_AUTOCAD, "فایلهای اتوکد", "فایل اتوکد"),
    (PERSON_FILE_CATEGORY_GOOGLE_EARTH, "فایلهای Google Earth", "فایل Google Earth"),
    (PERSON_FILE_CATEGORY_DOCUMENTS, "سایر مستندات", "سایر مستندات"),
]

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class EmptyPersonArchive(Exception):
    """شخص هیچ سابقه یا فایل قابل خروجی ندارد."""


def _clean_component(value: str, fallback: str) -> str:
    """پاک‌سازی نام پوشه/فایل برای Windows و Linux و جلوگیری از Path Traversal."""
    text = _CONTROL_CHARS.sub("", str(value or ""))
    text = safe_zip_filename(text, fallback)
    text = text.replace("..", " ").strip(" .")
    text = re.sub(r"\s+", " ", text)
    return text or fallback


def _unique_name(name: str, used: set[str]) -> str:
    """یکتا کردن نام داخل یک پوشه بدون بازنویسی فایل دیگر."""
    stem, extension = os.path.splitext(name)
    candidate = name
    counter = 2
    while candidate.lower() in used:
        candidate = f"{stem} ({counter}){extension}"
        counter += 1
    used.add(candidate.lower())
    return candidate


def _write_bytes(archive: zipfile.ZipFile, entry: str, data: bytes, compress_type: int) -> None:
    info = zipfile.ZipInfo(entry, date_time=timezone.localtime().timetuple()[:6])
    info.compress_type = compress_type
    info.external_attr = 0o600 << 16
    archive.writestr(info, data)


def _write_file_stream(archive: zipfile.ZipFile, entry: str, field_file, missing: list[str], label: str) -> bool:
    """کپی تکه‌ای یک فایل ذخیره‌شده در ZIP؛ در صورت نبود فایل، در گزارش ثبت می‌شود."""
    try:
        handle = field_file.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        missing.append(label)
        return False
    info = zipfile.ZipInfo(entry, date_time=timezone.localtime().timetuple()[:6])
    info.compress_type = zipfile.ZIP_STORED
    info.external_attr = 0o600 << 16
    with handle, archive.open(info, "w") as destination:
        shutil.copyfileobj(handle, destination, length=CHUNK_SIZE)
    return True


def _build_photoset_info_workbook(person, photoset, photos) -> bytes:
    """فایل «اطلاعات مجموعه.xlsx» برای شناسایی مجموعه تصاویر در خارج از سامانه."""
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "اطلاعات مجموعه"
    worksheet.sheet_view.rightToLeft = True
    rows = [
        ("عنوان", "اطلاعات مجموعه تصاویر"),
        ("نام شخص", person.full_name),
        ("نام رودخانه", photoset.river or ""),
        ("منطقه – روستا", photoset.region or ""),
        ("موضوع مجموعه", photoset.subject or ""),
        ("تاریخ ثبت", jalali_str(photoset.date)),
        ("توضیحات کلی مجموعه", photoset.description or ""),
    ]
    for row_index, (label, value) in enumerate(rows, start=1):
        label_cell = worksheet.cell(row=row_index, column=1, value=label)
        label_cell.font = Font(name="Vazirmatn", bold=True, size=10, color="1F4E5A")
        label_cell.alignment = Alignment(horizontal="right", vertical="center")
        label_cell.border = BORDER
        value_cell = worksheet.cell(row=row_index, column=2, value=value)
        value_cell.font = BODY_FONT
        value_cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
        value_cell.border = BORDER

    start_row = len(rows) + 2
    title_cell = worksheet.cell(row=start_row, column=1, value="فهرست تصاویر مجموعه")
    title_cell.font = Font(name="Vazirmatn", bold=True, size=10, color="1F4E5A")
    header_row = start_row + 1
    for column_index, header in enumerate(["نام فایل", "توضیحات تصویر"], start=1):
        cell = worksheet.cell(row=header_row, column=column_index, value=header)
        cell.font = HEADER_FONT
        cell.fill = HEADER_FILL
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = BORDER
    for offset, (entry_name, photo) in enumerate(photos, start=1):
        row = header_row + offset
        name_cell = worksheet.cell(row=row, column=1, value=entry_name)
        name_cell.font = BODY_FONT
        name_cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
        name_cell.border = BORDER
        desc_cell = worksheet.cell(row=row, column=2, value=photo.description or "")
        desc_cell.font = BODY_FONT
        desc_cell.alignment = Alignment(horizontal="right", vertical="center", wrap_text=True)
        desc_cell.border = BORDER
    worksheet.column_dimensions["A"].width = 38
    worksheet.column_dimensions["B"].width = 60
    workbook.properties.title = "اطلاعات مجموعه تصاویر"
    workbook.properties.creator = person.full_name
    from io import BytesIO

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def accessible_archive_sections(user) -> list[tuple[str, str, str]]:
    """بخش‌های قابل خروجی برای کاربر بر اساس سطح دسترسی او."""
    return [meta for meta in ARCHIVE_SECTIONS if user.can_access(meta[0])]


def build_person_archive(person, user):
    """ساخت فایل ZIP جامع پرونده شخص در یک فایل موقت خودحذف‌شونده.

    خروجی: (فایل موقت آماده ارسال، نام فایل ZIP)
    در صورت نبود هر سابقه قابل دسترسی، EmptyPersonArchive می‌دهد.
    """
    sections = accessible_archive_sections(user)
    include_images = user.can_access("images")
    photosets = []
    if include_images:
        photosets = list(person.photo_sets.prefetch_related("photos").order_by("-date", "-id"))
    person_files = list(person.files.all().order_by("uploaded_at", "id"))

    section_records = {}
    has_content = bool(photosets or person_files)
    for key, _folder, _prefix in sections:
        queryset = records_for_person(person, key)
        if queryset is None:
            continue
        records = list(queryset.order_by("-date", "-id"))
        if records:
            section_records[key] = records
            has_content = True
    if not has_content:
        raise EmptyPersonArchive()

    temp = tempfile.TemporaryFile()
    missing: list[str] = []
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
            for key, folder, prefix in sections:
                records = section_records.get(key)
                if not records:
                    continue
                used: set[str] = set()
                folder_name = _clean_component(folder, key)
                queryset = records_for_person(person, key).order_by("-date", "-id")
                workbook_bytes = build_section_workbook(key, queryset, user, {"person": person.full_name})
                excel_name = _unique_name(
                    _clean_component(f"{person.full_name} - {folder_name}", folder_name) + ".xlsx", used
                )
                _write_bytes(
                    archive,
                    f"{folder_name}/{excel_name}",
                    workbook_bytes,
                    zipfile.ZIP_DEFLATED,
                )
                model = queryset.model
                content_type = ContentType.objects.get_for_model(model)
                record_map = {record.pk: record for record in records}
                attachments = Attachment.objects.filter(
                    content_type=content_type, object_id__in=list(record_map)
                ).order_by("uploaded_at", "id")
                for attachment in attachments:
                    record = record_map.get(attachment.object_id)
                    raw_name = attachment.original_name or os.path.basename(attachment.file.name or "") or "file"
                    entry_base = _clean_component(f"{prefix}-شناسه-{attachment.object_id}-{raw_name}", "file")
                    entry_name = _unique_name(entry_base, used)
                    label = (
                        f"{folder_name} — {record} (شناسه {attachment.object_id}): فایل «{attachment.original_name}» یافت نشد."
                    )
                    _write_file_stream(
                        archive, f"{folder_name}/{entry_name}", attachment.file, missing, label
                    )

            # فایل‌های پیوست شخص؛ فقط پوشه‌های دارای فایل ساخته می‌شوند و خواندن صرف است
            for category, folder_label, default_base in PERSON_FILE_ARCHIVE_SPECS:
                category_files = [item for item in person_files if item.category == category]
                if not category_files:
                    continue
                files_folder = _clean_component(folder_label, category)
                used_files: set[str] = set()
                auto_counter = 0
                for person_file in category_files:
                    extension = (
                        person_file.extension
                        or os.path.splitext(person_file.original_name or "")[1].lstrip(".")
                    ).lower()
                    suffix = f".{extension}" if extension else ""
                    description = _clean_component(person_file.description, "")
                    if description:
                        base = description
                        if suffix and base.lower().endswith(suffix.lower()):
                            base = base[: -len(suffix)]
                        base = _clean_component(base, default_base)
                    else:
                        auto_counter += 1
                        number = to_persian_digits(auto_counter)
                        base = _clean_component(f"{default_base} {number}", default_base)
                    entry_name = _unique_name(base + suffix, used_files)
                    label = (
                        f"{files_folder} — فایل «{person_file.original_name}» "
                        f"(شناسه {person_file.pk}) یافت نشد."
                    )
                    _write_file_stream(
                        archive, f"{files_folder}/{entry_name}", person_file.file, missing, label
                    )

            if include_images and photosets:
                images_root = _clean_component(IMAGES_FOLDER, "تصاویر")
                used_folders: set[str] = set()
                fallback_counter = 0
                for photoset in photosets:
                    photos = list(photoset.photos.all().order_by("id"))
                    description = _clean_component(photoset.description, "")
                    if description:
                        base_name = description
                    else:
                        fallback_counter += 1
                        number = to_persian_digits(fallback_counter)
                        base_name = _clean_component(
                            f"{person.full_name} {number}", f"تصویر {number}"
                        )
                    set_folder = _unique_name(base_name, used_folders)
                    set_used: set[str] = set()
                    entries_for_info = []
                    for photo in photos:
                        raw_name = photo.original_name or os.path.basename(photo.file.name or "") or "image"
                        entry_name = _unique_name(_clean_component(raw_name, "image"), set_used)
                        label = (
                            f"{images_root}/{set_folder} — مجموعه «{photoset}»: تصویر «{raw_name}» یافت نشد."
                        )
                        _write_file_stream(
                            archive,
                            f"{images_root}/{set_folder}/{entry_name}",
                            photo.file,
                            missing,
                            label,
                        )
                        entries_for_info.append((entry_name, photo))
                    info_name = _unique_name(PHOTO_SET_META_FILE, set_used)
                    info_bytes = _build_photoset_info_workbook(person, photoset, entries_for_info)
                    _write_bytes(
                        archive,
                        f"{images_root}/{set_folder}/{info_name}",
                        info_bytes,
                        zipfile.ZIP_DEFLATED,
                    )

            if missing:
                lines = [
                    "گزارش خروجی کامل پرونده شخص",
                    f"نام شخص: {person.full_name}",
                    f"تاریخ تهیه خروجی: {jalali_str(timezone.localdate())}",
                    "",
                    "فایل‌های زیر در مسیر ذخیره‌سازی یافت نشدند و در ZIP قرار نگرفتند:",
                ]
                lines.extend(f"- {item}" for item in missing)
                report = "\r\n".join(lines) + "\r\n"
                _write_bytes(archive, REPORT_FILE, report.encode("utf-8-sig"), zipfile.ZIP_DEFLATED)
    except Exception:
        temp.close()
        raise
    temp.seek(0)
    filename = _clean_component(f"{person.full_name} - پرونده کامل", "پرونده کامل") + ".zip"
    return temp, filename


def _content_disposition(filename: str) -> str:
    """سرآیند دانلود با نام جایگزین ASCII و نام فارسی UTF-8 برای سازگاری Windows/Linux."""
    ascii_name = filename.encode("ascii", "ignore").decode().strip() or "person-archive.zip"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def build_person_archive_response(person, user):
    """پاسخ دانلود ZIP جامع پرونده شخص با فایل موقت خودحذف‌شونده پس از پاسخ."""
    temp, filename = build_person_archive(person, user)
    response = FileResponse(temp, content_type="application/zip")
    response["Content-Disposition"] = _content_disposition(filename)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "no-store"
    return response
