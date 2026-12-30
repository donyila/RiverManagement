"""اعتبارسنجی، ذخیره‌سازی و حذف فایل‌های پیوست پرونده شخص."""
from __future__ import annotations

import os
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction

from .images import delete_file_field
from .models import (
    PERSON_FILE_CATEGORIES,
    PERSON_FILE_CATEGORY_AUTOCAD,
    PERSON_FILE_CATEGORY_DOCUMENTS,
    PERSON_FILE_CATEGORY_GOOGLE_EARTH,
    PersonFile,
    format_file_size,
    person_file_category,
)

# دسته‌بندی فایل‌ها با پسوندهای مجاز (حروف بزرگ و کوچک یکسان پذیرفته می‌شوند)
CATEGORY_EXTENSIONS = {
    PERSON_FILE_CATEGORY_AUTOCAD: {"dwg", "dxf"},
    PERSON_FILE_CATEGORY_GOOGLE_EARTH: {"kmz", "kml"},
}

ALLOWED_EXTENSIONS = {
    str(ext).lower().lstrip(".") for ext in getattr(settings, "PERSON_FILE_EXTENSIONS", [])
}
ALLOWED_EXTENSIONS.update(ext for group in CATEGORY_EXTENSIONS.values() for ext in group)

OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
ZIP_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")

# امضای واقعی فایل‌های باینری؛ به MIME اعلام‌شده مرورگر اعتماد نمی‌شود
SIGNATURES = {
    "pdf": [b"%PDF"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "gif": [b"GIF87a", b"GIF89a"],
    "bmp": [b"BM"],
    "tif": [b"II*\x00", b"MM\x00*"],
    "tiff": [b"II*\x00", b"MM\x00*"],
    "webp_rip": [b"RIFF"],
    "doc": [OLE_SIGNATURE],
    "xls": [OLE_SIGNATURE],
    "ppt": [OLE_SIGNATURE],
    "docx": list(ZIP_SIGNATURES),
    "xlsx": list(ZIP_SIGNATURES),
    "pptx": list(ZIP_SIGNATURES),
    "odt": list(ZIP_SIGNATURES),
    "ods": list(ZIP_SIGNATURES),
    "zip": list(ZIP_SIGNATURES),
    "kmz": list(ZIP_SIGNATURES),
    "rar": [b"Rar!\x1a\x07"],
    "7z": [b"7z\xbc\xaf\x27\x1c"],
}

_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def max_file_size() -> int:
    return int(
        getattr(
            settings,
            "MAX_PERSON_FILE_SIZE",
            settings.MAX_PERSON_FILE_SIZE_MB * 1024 * 1024,
        )
    )


def allowed_extensions() -> set[str]:
    return set(ALLOWED_EXTENSIONS)


def allowed_formats_label() -> str:
    return "، ".join(sorted(ext.upper() for ext in allowed_extensions()))


def category_label(category: str) -> str:
    return dict(PERSON_FILE_CATEGORIES).get(category, category)


def sanitize_original_name(raw_name: str) -> str:
    """پاک‌سازی نام اصلی فایل و حذف هرگونه مسیر از نام ارسالی کاربر."""
    name = str(raw_name or "").replace("\\", "/")
    name = name.rsplit("/", 1)[-1]
    name = _CONTROL_CHARS.sub("", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        return "file"
    stem, extension = os.path.splitext(name)
    if len(name) > 255:
        extension = extension[:20]
        stem = stem[: 255 - len(extension)]
        name = f"{stem}{extension}"
    return name


def detect_extension(raw_name: str) -> str:
    stem, extension = os.path.splitext(str(raw_name or ""))
    if not stem.strip(" ."):
        # فایل‌هایی مانند «.dwg» پسوند معتبر ندارند
        return ""
    return extension.lower().lstrip(".")


def _read_head(uploaded_file, size: int = 2048) -> bytes:
    uploaded_file.seek(0)
    head = uploaded_file.read(size)
    uploaded_file.seek(0)
    return head or b""


def _validate_signature(extension: str, head: bytes, name: str) -> None:
    if extension == "dwg":
        # همه نسخه‌های DWG با سربرگ AC10xx شروع می‌شوند (مستقل از MIME مرورگر)
        prefix = head[:6]
        if not (prefix[:2] == b"AC" and prefix[2:].isdigit()):
            raise ValidationError(
                f"محتوای فایل «{name}» با فرمت DWG هم‌خوانی ندارد و پذیرفته نشد."
            )
        return
    if extension == "kml":
        text = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        if b"kml" not in text or not text.startswith((b"<?xml", b"<kml")):
            raise ValidationError(
                f"محتوای فایل «{name}» با فرمت KML هم‌خوانی ندارد و پذیرفته نشد."
            )
        return
    if extension == "webp":
        if not (head.startswith(b"RIFF") and head[8:12] == b"WEBP"):
            raise ValidationError(
                f"محتوای فایل «{name}» با پسوند آن هم‌خوانی ندارد و پذیرفته نشد."
            )
        return
    signatures = SIGNATURES.get(extension)
    if signatures and not any(head.startswith(sig) for sig in signatures):
        raise ValidationError(
            f"محتوای فایل «{name}» با پسوند آن هم‌خوانی ندارد و پذیرفته نشد."
        )


def validate_person_file(uploaded_file) -> tuple[str, str]:
    """اعتبارسنجی پسوند، حجم و محتوای واقعی فایل؛ خروجی: (نام اصلی، پسوند)."""
    raw_name = getattr(uploaded_file, "name", "") or ""
    extension = detect_extension(raw_name)
    if not extension:
        raise ValidationError(f"فایل «{raw_name}» پسوند معتبر ندارد و پذیرفته نمی‌شود.")
    if extension not in ALLOWED_EXTENSIONS:
        raise ValidationError(
            f"نوع فایل «{raw_name}» مجاز نیست. فرمت‌های مجاز: {allowed_formats_label()}"
        )
    max_bytes = max_file_size()
    size = getattr(uploaded_file, "size", 0) or 0
    if size > max_bytes:
        raise ValidationError(
            f"حجم فایل «{raw_name}» بیش از حد مجاز "
            f"({settings.MAX_PERSON_FILE_SIZE_MB} مگابایت — {format_file_size(max_bytes)}) است."
        )
    if size == 0:
        raise ValidationError(f"فایل «{raw_name}» خالی است.")
    _validate_signature(extension, _read_head(uploaded_file), sanitize_original_name(raw_name))
    return sanitize_original_name(raw_name), extension


def _save_one(person, uploaded_file, description: str, user=None) -> PersonFile:
    original_name, extension = validate_person_file(uploaded_file)
    category = person_file_category(extension)  # فقط سمت سرور، بدون اعتماد به مرورگر
    person_file = PersonFile(
        person=person,
        original_name=original_name,
        extension=extension,
        category=category,
        description=str(description or "").strip(),
        size=uploaded_file.size,
        uploaded_by=user if (user and getattr(user, "is_authenticated", False)) else None,
    )
    person_file.file.save(original_name, uploaded_file, save=False)
    try:
        person_file.save()
    except Exception:
        delete_file_field(person_file.file)
        raise
    return person_file


def save_person_file(person, uploaded_file, description="", user=None) -> PersonFile:
    """اعتبارسنجی و ذخیره یک فایل پیوست برای شخص."""
    return _save_one(person, uploaded_file, description, user)


def save_person_files(person, files, descriptions=None, user=None) -> list[PersonFile]:
    """ذخیره اتمیک چند فایل برای یک شخص؛ در خطا هیچ فایل بی‌ارتباط باقی نمی‌ماند."""
    descriptions = list(descriptions or [])
    saved: list[PersonFile] = []
    try:
        with transaction.atomic():
            for index, uploaded in enumerate(files or []):
                description = descriptions[index] if index < len(descriptions) else ""
                saved.append(_save_one(person, uploaded, description, user))
    except Exception:
        for item in saved:
            delete_file_field(item.file)
        raise
    return saved


def delete_person_file(person_file: PersonFile) -> None:
    """حذف هماهنگ رکورد و فایل فیزیکی."""
    field_file = person_file.file
    person_file.delete()
    delete_file_field(field_file)
