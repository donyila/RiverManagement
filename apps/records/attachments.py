"""اعتبارسنجی و ذخیره‌سازی فایل‌های پیوست."""
from __future__ import annotations

import os

from django.conf import settings
from django.core.exceptions import ValidationError

from .models import Attachment

ALLOWED_EXTENSIONS = set(settings.ATTACHMENT_EXTENSIONS)

# امضای واقعی فایل‌ها برای جلوگیری از جعل پسوند
SIGNATURES = {
    "pdf": [b"%PDF"],
    "png": [b"\x89PNG\r\n\x1a\n"],
    "jpg": [b"\xff\xd8\xff"],
    "jpeg": [b"\xff\xd8\xff"],
    "docx": [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"],
    "xlsx": [b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"],
    "doc": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
    "xls": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
}


def _read_signature(uploaded_file) -> bytes:
    uploaded_file.seek(0)
    head = uploaded_file.read(8)
    uploaded_file.seek(0)
    return head or b""


def validate_upload(uploaded_file) -> None:
    """بررسی پسوند، حجم و محتوای واقعی فایل بارگذاری‌شده."""
    name = getattr(uploaded_file, "name", "") or ""
    extension = os.path.splitext(name)[1].lower().lstrip(".")
    if extension not in ALLOWED_EXTENSIONS:
        allowed = "، ".join(sorted(ext.upper() for ext in ALLOWED_EXTENSIONS))
        raise ValidationError(f"نوع فایل «{name}» مجاز نیست. فرمت‌های مجاز: {allowed}")

    max_bytes = settings.MAX_ATTACHMENT_SIZE
    if uploaded_file.size > max_bytes:
        limit_mb = settings.MAX_ATTACHMENT_SIZE_MB
        raise ValidationError(f"حجم فایل «{name}» بیش از حد مجاز ({limit_mb} مگابایت) است.")
    if uploaded_file.size == 0:
        raise ValidationError(f"فایل «{name}» خالی است.")

    head = _read_signature(uploaded_file)
    signatures = SIGNATURES.get(extension, [])
    if signatures and not any(head.startswith(sig) for sig in signatures):
        raise ValidationError(
            f"محتوای فایل «{name}» با پسوند آن هم‌خوانی ندارد و به‌عنوان فایل معتبر پذیرفته نشد."
        )


def save_attachment(record, uploaded_file, user=None) -> Attachment:
    """ذخیره یک فایل پیوست برای رکورد و ثبت اطلاعات آن در پایگاه داده."""
    validate_upload(uploaded_file)
    from django.contrib.contenttypes.models import ContentType

    attachment = Attachment(
        content_type=ContentType.objects.get_for_model(record.__class__),
        object_id=record.pk,
        original_name=os.path.basename(uploaded_file.name)[:255],
        size=uploaded_file.size,
        uploaded_by=user if (user and user.is_authenticated) else None,
    )
    attachment.file.save(uploaded_file.name, uploaded_file, save=False)
    attachment.save()
    return attachment


def save_attachments(record, files, user=None) -> list[Attachment]:
    saved = []
    errors = []
    for uploaded_file in files or []:
        try:
            validate_upload(uploaded_file)
        except ValidationError as exc:
            errors.append(" ".join(exc.messages))
            continue
        saved.append(save_attachment(record, uploaded_file, user))
    if errors:
        raise ValidationError(errors)
    return saved


def delete_attachment(attachment: Attachment) -> None:
    """حذف فایل فیزیکی و رکورد پایگاه داده آن."""
    storage, name = attachment.file.storage, attachment.file.name
    attachment.delete()
    if name and storage.exists(name):
        storage.delete(name)


def attachment_owner_allowed(user, attachment: Attachment) -> bool:
    """کنترل دسترسی به فایل پیوست بر اساس بخش مربوطه."""
    if not user or not user.is_authenticated:
        return False
    record = attachment.content_object
    if record is None:
        return user.is_manager
    return user.can_access(getattr(record, "section_key", ""))
