"""سیگنال‌های حذف فیزیکی فایل‌های تصاویر، بندانگشتی‌ها و فایل‌های اشخاص."""
from django.db import transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver

from .images import delete_file_field
from .models import PersonFile, Photo


@receiver(post_delete, sender=Photo)
def delete_photo_files(sender, instance, **kwargs):
    """با حذف رکورد تصویر (یا حذف مجموعه به‌صورت آبشاری) فایل فیزیکی حذف می‌شود."""
    delete_file_field(instance.file)
    delete_file_field(instance.thumbnail)


@receiver(post_delete, sender=PersonFile)
def delete_person_file_content(sender, instance, **kwargs):
    """حذف فیزیکی فایل شخص پس از حذف رکورد (یا حذف آبشاری شخص)."""
    field_file = instance.file
    transaction.on_commit(lambda: delete_file_field(field_file))
