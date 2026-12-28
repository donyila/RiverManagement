"""سرویس ماژول تصاویر: اعتبارسنجی، ذخیره فایل و بندانگشتی، حذف و ساخت ZIP."""
from __future__ import annotations

import io
import os
import re
import shutil
import tempfile
import uuid
import zipfile

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError

ALLOWED_EXTENSIONS = set(getattr(settings, "IMAGE_EXTENSIONS", ["jpg", "jpeg", "png", "webp"]))

# امضای واقعی فایل تصویر
SIGNATURES = {
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "webp": [b"RIFF"],
}

FORMAT_BY_EXTENSION = {"jpg": "JPEG", "jpeg": "JPEG", "png": "PNG", "webp": "WEBP"}

# سقف ابعاد تصویر برای جلوگیری از مصرف بی‌رویه حافظه (مگاپیکسل)
MAX_IMAGE_PIXELS = 50_000_000


def max_image_size() -> int:
    return int(getattr(settings, "MAX_IMAGE_SIZE", settings.MAX_IMAGE_SIZE_MB * 1024 * 1024))


def max_images_per_set() -> int:
    return int(getattr(settings, "MAX_IMAGES_PER_SET", 20))


def _read_signature(uploaded_file) -> bytes:
    uploaded_file.seek(0)
    head = uploaded_file.read(16)
    uploaded_file.seek(0)
    return head or b""


def validate_image(uploaded_file) -> None:
    """بررسی پسوند، حجم، امضای واقعی و سالم بودن تصویر."""
    name = getattr(uploaded_file, "name", "") or ""
    extension = os.path.splitext(name)[1].lower().lstrip(".")
    if extension not in ALLOWED_EXTENSIONS:
        allowed = "، ".join(sorted(ext.upper() for ext in ALLOWED_EXTENSIONS))
        raise ValidationError(f"فایل «{name}» تصویر مجاز نیست. فرمت‌های مجاز: {allowed}")

    if uploaded_file.size == 0:
        raise ValidationError(f"فایل «{name}» خالی است.")
    limit = max_image_size()
    if uploaded_file.size > limit:
        raise ValidationError(
            f"حجم تصویر «{name}» بیش از حد مجاز ({settings.MAX_IMAGE_SIZE_MB} مگابایت) است."
        )

    head = _read_signature(uploaded_file)
    signatures = SIGNATURES.get(extension, [])
    if extension == "webp":
        valid = head.startswith(b"RIFF") and head[8:12] == b"WEBP"
    else:
        valid = any(head.startswith(sig) for sig in signatures)
    if not valid:
        raise ValidationError(f"محتوای فایل «{name}» با پسوند تصویر هم‌خوانی ندارد.")

    # بررسی سالم بودن تصویر و نوع واقعی با Pillow (بدون بارگذاری کامل در حافظه)
    uploaded_file.seek(0)
    try:
        with Image.open(uploaded_file) as image:
            detected = (image.format or "").upper()
            width, height = image.size
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        raise ValidationError(f"تصویر «{name}» معتبر نیست یا آسیب‌دیده است.")
    finally:
        uploaded_file.seek(0)

    expected = FORMAT_BY_EXTENSION.get(extension)
    if expected and detected != expected:
        raise ValidationError(f"نوع واقعی تصویر «{name}» با پسوند آن هم‌خوانی ندارد.")
    if width * height > MAX_IMAGE_PIXELS:
        raise ValidationError(f"ابعاد تصویر «{name}» بیش از حد مجاز است.")


def build_thumbnail(uploaded_file) -> bytes | None:
    """ساخت بندانگشتی JPEG کم‌حجم با حداکثر ابعاد تنظیم‌شده."""
    uploaded_file.seek(0)
    try:
        with Image.open(uploaded_file) as image:
            image = image.convert("RGB")
            image.thumbnail(tuple(getattr(settings, "IMAGE_THUMBNAIL_SIZE", (480, 480))))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=78, optimize=True)
            return buffer.getvalue()
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    finally:
        uploaded_file.seek(0)


def save_photo(photoset, uploaded_file, description: str = "", user=None):
    """اعتبارسنجی و ذخیره یک تصویر همراه توضیحات اختصاصی آن."""
    from .models import Photo

    validate_image(uploaded_file)
    original_name = os.path.basename(getattr(uploaded_file, "name", "") or "")[:255] or "image"
    size = uploaded_file.size
    thumbnail_bytes = build_thumbnail(uploaded_file)
    uploaded_file.seek(0)
    photo = Photo(
        photoset=photoset,
        original_name=original_name,
        description=(description or "").strip(),
        size=size,
        uploaded_by=user if (user and getattr(user, "is_authenticated", False)) else None,
    )
    photo.file.save(original_name, uploaded_file, save=False)
    if thumbnail_bytes:
        photo.thumbnail.save(f"{uuid.uuid4().hex}.jpg", ContentFile(thumbnail_bytes), save=False)
    photo.save()
    return photo


def delete_file_field(field_file) -> None:
    """حذف فیزیکی فایل با مدیریت خطای نبود فایل."""
    if not field_file:
        return
    storage, name = field_file.storage, field_file.name
    if not name:
        return
    try:
        if storage.exists(name):
            storage.delete(name)
    except OSError:
        pass


def safe_zip_filename(value: str, fallback: str = "تصاویر") -> str:
    """پاک‌سازی نام فایل خروجی از نویسه‌های غیرمجاز و مسیر."""
    text = os.path.basename(str(value or "")).replace("\x00", "")
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    return text or fallback


def photoset_zip_filename(photoset) -> str:
    """نام فایل ZIP از نام شخص و منطقه - روستا."""
    person_name = safe_zip_filename(getattr(photoset.person, "full_name", ""), "بدون نام")
    region = safe_zip_filename(photoset.region, "")
    if region:
        return f"{person_name} - {region}.zip"
    return f"{person_name}.zip"


def unique_zip_name(original_name: str, used: set[str]) -> str:
    """نام یکتا داخل ZIP تا هیچ تصویری روی تصویر دیگر نوشته نشود."""
    base = safe_zip_filename(original_name, "image")
    if "." not in base:
        base += ".jpg"
    stem, extension = os.path.splitext(base)
    candidate = base
    counter = 2
    while candidate.lower() in used:
        candidate = f"{stem} ({counter}){extension}"
        counter += 1
    used.add(candidate.lower())
    return candidate


def build_zip_response(photos, filename: str):
    """ساخت پاسخ ZIP به‌صورت جریانی و کم‌مصرف حافظه با فایل موقت خودحذف‌شونده.

    فایل موقت (TemporaryFile) بعد از بسته شدن پاسخ توسط جنگو خودکار حذف می‌شود
    و فضایی روی سرور باقی نمی‌ماند. تصاویر به‌صورت تکه‌ای کپی می‌شوند.
    """
    from django.http import FileResponse

    temp = tempfile.TemporaryFile()
    used: set[str] = set()
    with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
        for photo in photos:
            entry_name = unique_zip_name(photo.original_name or os.path.basename(photo.file.name), used)
            try:
                handle = photo.file.open("rb")
            except (FileNotFoundError, OSError):
                continue
            with handle, archive.open(entry_name, "w") as destination:
                shutil.copyfileobj(handle, destination, length=256 * 1024)
    temp.seek(0)
    response = FileResponse(temp, as_attachment=True, filename=safe_zip_filename(filename), content_type="application/zip")
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "no-store"
    return response
