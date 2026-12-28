"""تهیه و بازیابی نسخه پشتیبان از پایگاه داده و فایل‌های پیوست."""
from __future__ import annotations

import json
import shutil
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import transaction
from django.utils import timezone

from apps.records.models import Attachment, Person, Photo, PhotoSet
from apps.records.registry import SECTIONS

from .jalali import jalali_datetime_str
from .models import AuditLog

MANIFEST_NAME = "manifest.json"
DATABASE_NAME = "database.json"
MEDIA_PREFIX = "media/"
EXCLUDED_APPS = ["sessions", "admin"]


def backups_dir() -> Path:
    path = Path(settings.BACKUP_ROOT)
    path.mkdir(parents=True, exist_ok=True)
    return path


def _record_counts() -> dict:
    return {key: section["model"].objects.count() for key, section in SECTIONS.items()}


def create_backup(user=None, note: str = "") -> Path:
    """ساخت فایل ZIP شامل داده‌های پایگاه داده و تمام فایل‌های پیوست."""
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    target = backups_dir() / f"backup-{stamp}.zip"
    # جلوگیری از بازنویسی نسخه پشتیبان موجود در همان ثانیه
    counter = 2
    while target.exists():
        target = backups_dir() / f"backup-{stamp}-{counter}.zip"
        counter += 1
    media_root = Path(settings.MEDIA_ROOT)
    file_count = 0

    with tempfile.TemporaryDirectory() as tmp:
        json_path = Path(tmp) / DATABASE_NAME
        with open(json_path, "w", encoding="utf-8") as handle:
            call_command("dumpdata", exclude=EXCLUDED_APPS, indent=1, stdout=handle)

        manifest = {
            "format_version": 1,
            "created_at": timezone.localtime().isoformat(),
            "created_at_jalali": jalali_datetime_str(timezone.now()),
            "created_by": getattr(user, "display_name", "") or "سیستم",
            "note": note,
            "records": _record_counts(),
            "attachments": Attachment.objects.count(),
        }
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.write(json_path, DATABASE_NAME)
            archive.writestr(MANIFEST_NAME, json.dumps(manifest, ensure_ascii=False, indent=1))
            if media_root.exists():
                for file_path in sorted(media_root.rglob("*")):
                    if file_path.is_file():
                        archive.write(
                            file_path, MEDIA_PREFIX + file_path.relative_to(media_root).as_posix()
                        )
                        file_count += 1
    AuditLog.objects.create(
        user=user if (user and user.is_authenticated) else None,
        action=AuditLog.Action.BACKUP,
        description=f"تهیه نسخه پشتیبان: {target.name} ({file_count} فایل پیوست)",
    )
    return target


def safe_backup_path(name: str) -> Path:
    """مسیر امن فایل پشتیبان در پوشه مجاز."""
    base = backups_dir().resolve()
    candidate = (base / Path(name).name).resolve()
    if base not in candidate.parents and candidate != base:
        raise ValueError("مسیر فایل پشتیبان معتبر نیست.")
    if candidate.suffix.lower() != ".zip" or not candidate.exists():
        raise FileNotFoundError("فایل پشتیبان یافت نشد.")
    return candidate


def list_backups() -> list[dict]:
    items = []
    for path in sorted(backups_dir().glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
        info = {
            "name": path.name,
            "size": path.stat().st_size,
            "modified": datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.get_current_timezone()),
            "records": None,
            "created_by": "",
        }
        try:
            with zipfile.ZipFile(path) as archive:
                manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
                info["records"] = sum(manifest.get("records", {}).values())
                info["attachments"] = manifest.get("attachments", 0)
                info["created_by"] = manifest.get("created_by", "")
                info["created_at"] = manifest.get("created_at_jalali", "")
        except (KeyError, zipfile.BadZipFile, json.JSONDecodeError):
            info["corrupt"] = True
        items.append(info)
    return items


def delete_backup(name: str) -> None:
    path = safe_backup_path(name)
    path.unlink()


def restore_backup(zip_path, user=None) -> dict:
    """بازیابی پایگاه داده و فایل‌های پیوست از فایل پشتیبان."""
    zip_path = Path(zip_path)
    if not zipfile.is_zipfile(zip_path):
        raise ValueError("فایل انتخاب‌شده یک فایل پشتیبان معتبر (ZIP) نیست.")

    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        if DATABASE_NAME not in names:
            raise ValueError("ساختار فایل پشتیبان معتبر نیست؛ فایل database.json یافت نشد.")
        try:
            manifest = json.loads(archive.read(MANIFEST_NAME).decode("utf-8"))
        except (KeyError, json.JSONDecodeError):
            manifest = {}

        with tempfile.TemporaryDirectory() as tmp:
            json_path = Path(tmp) / DATABASE_NAME
            with archive.open(DATABASE_NAME) as source, open(json_path, "wb") as destination:
                shutil.copyfileobj(source, destination)
            payload = json.loads(json_path.read_text(encoding="utf-8"))
            if not isinstance(payload, list):
                raise ValueError("محتوای فایل پشتیبان قابل خواندن نیست.")

            safety_path = create_backup(user, note="پشتیبان خودکار پیش از بازیابی")

            media_root = Path(settings.MEDIA_ROOT)
            media_root.mkdir(parents=True, exist_ok=True)
            restored_files = 0
            for member in names:
                if not member.startswith(MEDIA_PREFIX) or member.endswith("/"):
                    continue
                relative = Path(member[len(MEDIA_PREFIX):])
                if relative.is_absolute() or ".." in relative.parts:
                    continue
                destination = media_root / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(member) as source, open(destination, "wb") as target_file:
                    shutil.copyfileobj(source, target_file)
                restored_files += 1

            with transaction.atomic():
                Attachment.objects.all().delete()
                for section in SECTIONS.values():
                    section["model"].objects.all().delete()
                # مدل‌های ماژول تصاویر و اشخاص هم پیش از بازیابی پاک می‌شوند تا
                # بارگذاری داده‌های پشتیبان بدون تعارض شناسه انجام شود.
                Photo.objects.all().delete()
                PhotoSet.objects.all().delete()
                Person.objects.all().delete()
                AuditLog.objects.all().delete()
                call_command("loaddata", str(json_path), verbosity=0)

    AuditLog.objects.create(
        user=user if (user and user.is_authenticated) else None,
        action=AuditLog.Action.RESTORE,
        description=(
            f"بازیابی از نسخه پشتیبان {zip_path.name}؛ "
            f"{restored_files} فایل پیوست بازیابی شد. پشتیبان ایمنی: {safety_path.name}"
        ),
    )
    return {
        "records": _record_counts(),
        "attachments": restored_files,
        "manifest": manifest,
        "safety_backup": safety_path.name,
    }
