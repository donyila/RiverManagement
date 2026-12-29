"""تست‌های ماژول تصاویر و ماژول مرکزی اشخاص."""
from __future__ import annotations

import io
import shutil
import tempfile
import zipfile
from datetime import date
from urllib.parse import unquote

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook
from PIL import Image

from apps.accounts.models import User
from apps.core.constants import OTHER_VALUE

from .models import (
    Announcement,
    Inquiry,
    Judicial,
    Person,
    Photo,
    PhotoSet,
    Release,
    Samab,
)
from .persons import normalize_person_name

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-test-media-modules-")
TEST_BACKUP_ROOT = tempfile.mkdtemp(prefix="river-test-backups-modules-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)
    shutil.rmtree(TEST_BACKUP_ROOT, ignore_errors=True)


def image_bytes(fmt="PNG", color="red", size=(24, 24)):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format=fmt)
    return buffer.getvalue()


def image_file(name="photo.png", fmt="PNG", color="red"):
    content_type = {"PNG": "image/png", "JPEG": "image/jpeg", "WEBP": "image/webp"}[fmt]
    return SimpleUploadedFile(name, image_bytes(fmt=fmt, color=color), content_type=content_type)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, BACKUP_ROOT=TEST_BACKUP_ROOT)
class BaseModuleTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="module_manager",
            password="ManagerPass123",
            role=User.Role.MANAGER,
            full_name="مدیر ماژول",
        )
        cls.user = User.objects.create_user(
            username="module_user",
            password="UserPass123",
            role=User.Role.USER,
            full_name="کاربر ماژول",
            allowed_sections=[
                "announcement", "inquiry", "samab", "judicial", "release", "images", "persons",
            ],
            can_edit=True,
        )
        cls.viewer = User.objects.create_user(
            username="module_viewer",
            password="ViewerPass123",
            role=User.Role.USER,
            allowed_sections=["images", "persons"],
            can_edit=False,
        )
        cls.outsider = User.objects.create_user(
            username="module_outsider",
            password="OutsiderPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
        )

    def photoset_payload(self, **overrides):
        data = {
            "person": "",
            "person_name": "علی محمدی",
            "person_create": "1",
            "person_selected": "",
            "river": "کارون",
            "river_other": "",
            "region": "روستای کوت نصار",
            "subject": "ساخت و ساز",
            "subject_other": "",
            "date": "1403/05/12",
            "description": "توضیحات کلی مجموعه",
        }
        data.update(overrides)
        return data


class ImageModuleTests(BaseModuleTestCase):
    def setUp(self):
        self.client.force_login(self.user)

    def test_create_photoset_with_single_image(self):
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(images=[image_file("one.png")], image_descriptions=["توضیح تصویر اول"]),
        )
        self.assertEqual(response.status_code, 302)
        photoset = PhotoSet.objects.get()
        self.assertEqual(photoset.person.full_name, "علی محمدی")
        self.assertEqual(photoset.region, "روستای کوت نصار")
        self.assertEqual(photoset.subject, "ساخت و ساز")
        self.assertEqual(photoset.date, date(2024, 8, 2))
        self.assertEqual(photoset.description, "توضیحات کلی مجموعه")
        photo = photoset.photos.get()
        self.assertEqual(photo.description, "توضیح تصویر اول")
        self.assertEqual(photo.original_name, "one.png")
        self.assertTrue(photo.file.storage.exists(photo.file.name))
        self.assertTrue(photo.thumbnail.storage.exists(photo.thumbnail.name))
        # نام امن فایل ذخیره شده، نام اصلی حفظ شده است
        self.assertNotIn("one.png", photo.file.name)

    def test_create_photoset_with_multiple_images_and_distinct_descriptions(self):
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[image_file("a.png"), image_file("b.jpg", fmt="JPEG", color="blue")],
                image_descriptions=["شرح الف", "شرح ب"],
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset = PhotoSet.objects.get()
        photos = list(photoset.photos.all())
        self.assertEqual(len(photos), 2)
        self.assertEqual([p.description for p in photos], ["شرح الف", "شرح ب"])
        self.assertEqual([p.original_name for p in photos], ["a.png", "b.jpg"])

    def test_webp_and_jpeg_extensions_are_accepted(self):
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[
                    image_file("w.webp", fmt="WEBP", color="green"),
                    image_file("j.jpeg", fmt="JPEG", color="yellow"),
                ],
                image_descriptions=["", ""],
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Photo.objects.count(), 2)

    def test_form_has_file_picker_dropzone_preview_requirements(self):
        response = self.client.get(reverse("images_create"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'type="file"')
        self.assertContains(response, 'name="images"')
        self.assertContains(response, "multiple")
        self.assertContains(response, "data-images-zone")
        self.assertContains(response, "data-images-preview")
        self.assertContains(response, "js/images.js")
        from pathlib import Path

        script = Path(__file__).resolve().parent.parent.parent / "static" / "js" / "images.js"
        content = script.read_text(encoding="utf-8")
        self.assertIn("dragover", content)
        self.assertIn("drop", content)
        self.assertIn("createObjectURL", content)  # پیش‌نمایش قبل از ثبت
        self.assertIn("حذف از انتخاب", content)  # حذف تصویر انتخاب‌شده قبل از ثبت
        self.assertIn("image_descriptions", content)  # توضیحات هر تصویر

    def test_non_image_file_is_rejected(self):
        bad = SimpleUploadedFile("note.txt", b"hello world", content_type="text/plain")
        response = self.client.post(
            reverse("images_create"), self.photoset_payload(images=[bad])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "تصویر مجاز نیست")
        self.assertEqual(PhotoSet.objects.count(), 0)

    def test_fake_image_signature_is_rejected(self):
        fake = SimpleUploadedFile("fake.png", b"<html>not an image</html>", content_type="image/png")
        response = self.client.post(
            reverse("images_create"), self.photoset_payload(images=[fake])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(PhotoSet.objects.count(), 0)
        self.assertEqual(Photo.objects.count(), 0)

    def test_image_size_limit_is_enforced(self):
        big = image_file("big.png", color="purple")
        with self.settings(MAX_IMAGE_SIZE=10, MAX_IMAGE_SIZE_MB=1):
            response = self.client.post(
                reverse("images_create"), self.photoset_payload(images=[big])
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "بیش از حد مجاز")
        self.assertEqual(PhotoSet.objects.count(), 0)

    def test_max_images_per_set_is_enforced(self):
        with self.settings(MAX_IMAGES_PER_SET=1):
            response = self.client.post(
                reverse("images_create"),
                self.photoset_payload(images=[image_file("a.png"), image_file("b.png")]),
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "حداکثر")
        self.assertEqual(PhotoSet.objects.count(), 0)

    def test_subject_other_is_required_and_saved(self):
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(subject=OTHER_VALUE, subject_other="", images=[image_file()]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "موضوع را وارد کنید")
        self.assertEqual(PhotoSet.objects.count(), 0)

        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                subject=OTHER_VALUE, subject_other="تخلیه نخاله", images=[image_file()]
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PhotoSet.objects.get().subject, "تخلیه نخاله")

    def test_create_requires_at_least_one_image(self):
        response = self.client.post(reverse("images_create"), self.photoset_payload())
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "حداقل یک تصویر")
        self.assertEqual(PhotoSet.objects.count(), 0)

    def test_gallery_list_shows_card_information(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(images=[image_file()], image_descriptions=["توضیح"]),
        )
        response = self.client.get(reverse("images_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "علی محمدی")
        self.assertContains(response, "روستای کوت نصار")
        self.assertContains(response, "ساخت و ساز")
        self.assertContains(response, "۱۴۰۳/۰۵/۱۲")
        self.assertContains(response, "دریافت تصاویر ZIP")

    def test_gallery_search_and_filters_and_sort(self):
        person_a = Person.objects.create(full_name="علی محمدی")
        person_b = Person.objects.create(full_name="حسن کریمی")
        old_set = PhotoSet.objects.create(
            person=person_a, river="کارون", region="روستای کوت نصار", subject="ساخت و ساز",
            date=date(2024, 1, 1),
        )
        new_set = PhotoSet.objects.create(
            person=person_b, river="اروند", region="روستای ساحلی", subject="تخریب سیل‌بند",
            date=date(2025, 1, 1),
        )
        Photo.objects.create(
            photoset=old_set, original_name="a.png",
            file=SimpleUploadedFile("a.png", image_bytes(), content_type="image/png"),
        )
        Photo.objects.create(
            photoset=new_set, original_name="b.png",
            file=SimpleUploadedFile("b.png", image_bytes(color="blue"), content_type="image/png"),
        )
        response = self.client.get(reverse("images_list"), {"q": "علی"})
        self.assertContains(response, old_set.region)
        self.assertNotContains(response, new_set.region)

        response = self.client.get(reverse("images_list"), {"river": "اروند"})
        self.assertContains(response, new_set.region)
        self.assertNotContains(response, old_set.region)

        response = self.client.get(reverse("images_list"), {"subject": "تخریب سیل‌بند"})
        self.assertContains(response, new_set.region)
        self.assertNotContains(response, old_set.region)

        response = self.client.get(reverse("images_list"), {"region": "ساحلی"})
        self.assertContains(response, new_set.region)
        self.assertNotContains(response, old_set.region)

        response = self.client.get(reverse("images_list"), {"date_from": "1403/10/01"})
        self.assertContains(response, new_set.region)
        self.assertNotContains(response, old_set.region)

        response = self.client.get(reverse("images_list"), {"sort": "oldest"})
        content = response.content.decode("utf-8")
        self.assertLess(content.find(old_set.region), content.find(new_set.region))

    def test_edit_photoset_updates_descriptions_and_adds_image(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(images=[image_file("first.png")], image_descriptions=["قدیمی"]),
        )
        photoset = PhotoSet.objects.get()
        photo = photoset.photos.get()
        response = self.client.post(
            reverse("images_update", args=[photoset.pk]),
            self.photoset_payload(
                region="روستای جدید",
                description="توضیح کلی ویرایش‌شده",
                **{f"photo_description_{photo.pk}": "توضیح ویرایش‌شده"},
                images=[image_file("second.png", color="green")],
                image_descriptions=["توضیح تصویر جدید"],
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset.refresh_from_db()
        photo.refresh_from_db()
        self.assertEqual(photoset.region, "روستای جدید")
        self.assertEqual(photoset.description, "توضیح کلی ویرایش‌شده")
        self.assertEqual(photo.description, "توضیح ویرایش‌شده")
        self.assertEqual(photoset.photos.count(), 2)
        new_photo = photoset.photos.exclude(pk=photo.pk).get()
        self.assertEqual(new_photo.description, "توضیح تصویر جدید")

    def test_update_rejects_too_many_images(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(images=[image_file("first.png")]),
        )
        photoset = PhotoSet.objects.get()
        with self.settings(MAX_IMAGES_PER_SET=1):
            response = self.client.post(
                reverse("images_update", args=[photoset.pk]),
                self.photoset_payload(images=[image_file("extra.png")]),
            )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "حداکثر")
        self.assertEqual(photoset.photos.count(), 1)

    def test_delete_single_photo_removes_record_and_files(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[image_file("one.png"), image_file("two.png", color="blue")],
                image_descriptions=["شرح یک", "شرح دو"],
            ),
        )
        photoset = PhotoSet.objects.get()
        photo = photoset.photos.first()
        file_name, thumb_name = photo.file.name, photo.thumbnail.name
        storage = photo.file.storage
        response = self.client.post(reverse("photo_delete", args=[photo.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(photoset.photos.count(), 1)
        self.assertFalse(Photo.objects.filter(pk=photo.pk).exists())
        self.assertFalse(storage.exists(file_name))
        self.assertFalse(storage.exists(thumb_name))

    def test_update_remove_photo_also_deletes_file(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(images=[image_file("one.png")]),
        )
        photoset = PhotoSet.objects.get()
        photo = photoset.photos.get()
        file_name = photo.file.name
        storage = photo.file.storage
        response = self.client.post(
            reverse("images_update", args=[photoset.pk]),
            self.photoset_payload(remove_photos=[str(photo.pk)]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(photoset.photos.count(), 0)
        self.assertFalse(storage.exists(file_name))

    def test_zip_download_filename_and_contents(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[image_file("one.png"), image_file("two.jpg", fmt="JPEG", color="blue")],
                image_descriptions=["شرح یک", "شرح دو"],
            ),
        )
        photoset = PhotoSet.objects.get()
        response = self.client.get(reverse("images_zip", args=[photoset.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        disposition = response["Content-Disposition"]
        self.assertIn("attachment", disposition)
        self.assertIn("علی محمدی - روستای کوت نصار.zip", unquote(disposition))
        content = b"".join(response.streaming_content)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            self.assertEqual(sorted(names), ["one.png", "two.jpg"])
            self.assertTrue(all(archive.read(name) for name in names))

    def test_zip_duplicate_names_get_unique_names(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[image_file("same.png"), image_file("same.png", color="blue")],
            ),
        )
        photoset = PhotoSet.objects.get()
        response = self.client.get(reverse("images_zip", args=[photoset.pk]))
        content = b"".join(response.streaming_content)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            self.assertEqual(len(names), 2)
            self.assertEqual(len(set(names)), 2)
            self.assertIn("same.png", names)
            self.assertIn("same (2).png", names)
            # محتوای دو تصویر باید متفاوت باشد (هیچ تصویری روی دیگری نوشته نشود)
            self.assertNotEqual(archive.read(names[0]), archive.read(names[1]))

    def test_delete_photoset_removes_all_files(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[image_file("one.png"), image_file("two.png", color="blue")],
            ),
        )
        photoset = PhotoSet.objects.get()
        stored = [(p.file.name, p.thumbnail.name, p.file.storage) for p in photoset.photos.all()]
        # حذف مجموعه فقط توسط مدیر سیستم انجام می‌شود
        self.assertEqual(self.client.post(reverse("images_delete", args=[photoset.pk])).status_code, 403)
        self.client.force_login(self.manager)
        response = self.client.post(reverse("images_delete", args=[photoset.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(PhotoSet.objects.exists())
        self.assertFalse(Photo.objects.exists())
        for file_name, thumb_name, storage in stored:
            self.assertFalse(storage.exists(file_name))
            self.assertFalse(storage.exists(thumb_name))

    def test_permissions_and_access_control(self):
        self.client.logout()
        response = self.client.get(reverse("images_list"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("images_list")).status_code, 403)

        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("images_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("images_create")).status_code, 403)
        response = self.client.post(
            reverse("images_create"), self.photoset_payload(images=[image_file()])
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(PhotoSet.objects.count(), 0)

    def test_photo_file_requires_access(self):
        person = Person.objects.create(full_name="علی محمدی")
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        photo = Photo.objects.create(
            photoset=photoset, original_name="a.png",
            file=SimpleUploadedFile("a.png", image_bytes(), content_type="image/png"),
        )
        self.assertEqual(self.client.get(reverse("photo_image", args=[photo.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("photo_thumbnail", args=[photo.pk])).status_code, 200)

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("photo_image", args=[photo.pk])).status_code, 403)

    def test_photoset_detail_shows_photo_description_and_lightbox(self):
        self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                images=[image_file("one.png")], image_descriptions=["توضیح اختصاصی عکس"]
            ),
        )
        photoset = PhotoSet.objects.get()
        response = self.client.get(reverse("images_detail", args=[photoset.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "توضیح اختصاصی عکس")
        self.assertContains(response, "data-lightbox-item")
        self.assertContains(response, 'id="lightbox"')


class PersonModuleTests(BaseModuleTestCase):
    def setUp(self):
        self.client.force_login(self.user)

    def create_record_in_each_section(self, name="علی محمدی"):
        Announcement.objects.create(
            violator_name=name, date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        Inquiry.objects.create(
            applicant_name=name, date=date(2024, 1, 2), river="کارون", samir_registered=True
        )
        Samab.objects.create(applicant_name=name, date=date(2024, 1, 3), river="کارون")
        Judicial.objects.create(
            violator_name=name, date=date(2024, 1, 4), river="کارون", violation_type="ساخت و ساز"
        )
        Release.objects.create(
            violator_name=name, date=date(2024, 1, 5), river="کارون", violation_type="ساخت و ساز",
            released_area=2,
        )

    def test_persons_collected_from_all_sections_without_duplicates(self):
        self.create_record_in_each_section("علی محمدی")
        self.assertEqual(Person.objects.count(), 1)
        person = Person.objects.get()
        self.assertEqual(person.announcements.count(), 1)
        self.assertEqual(person.inquiries.count(), 1)
        self.assertEqual(person.samabs.count(), 1)
        self.assertEqual(person.judicials.count(), 1)
        self.assertEqual(person.releases.count(), 1)

    def test_arabic_persian_normalization_prevents_duplicate(self):
        self.assertEqual(normalize_person_name("علي كريمي"), normalize_person_name("علی کریمی"))
        self.assertEqual(normalize_person_name("  علی   محمدی "), normalize_person_name("علی محمدی"))
        self.assertEqual(normalize_person_name("علی\u200cمحمدی"), normalize_person_name("علی محمدی"))
        Announcement.objects.create(
            violator_name="علي كريمي", date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        Inquiry.objects.create(
            applicant_name="علی کریمی", date=date(2024, 1, 2), river="کارون"
        )
        self.assertEqual(Person.objects.count(), 1)
        self.assertEqual(Person.objects.get().announcements.count(), 1)
        self.assertEqual(Person.objects.get().inquiries.count(), 1)

    def test_persons_list_shows_counts_and_total(self):
        self.create_record_in_each_section("علی محمدی")
        Announcement.objects.create(
            violator_name="حسن کریمی", date=date(2024, 2, 1), river="اروند", violation_type="ساخت و ساز"
        )
        person = Person.objects.get(full_name="علی محمدی")
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        Photo.objects.create(
            photoset=photoset, original_name="a.png",
            file=SimpleUploadedFile("a.png", image_bytes(), content_type="image/png"),
        )
        response = self.client.get(reverse("persons_list"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "۲ شخص")
        self.assertContains(response, "علی محمدی")
        self.assertContains(response, "حسن کریمی")
        row = next(item for item in response.context["persons"] if item.full_name == "علی محمدی")
        self.assertEqual(row.announcement_count, 1)
        self.assertEqual(row.release_count, 1)
        self.assertEqual(row.photo_set_count, 1)
        other_row = next(item for item in response.context["persons"] if item.full_name == "حسن کریمی")
        self.assertEqual(other_row.announcement_count, 1)

        response = self.client.get(reverse("persons_list"), {"q": "حسن"})
        self.assertContains(response, "حسن کریمی")
        self.assertNotContains(response, "علی محمدی")

        response = self.client.get(reverse("persons_list"), {"sort": "total_desc"})
        names = [item.full_name for item in response.context["persons"]]
        self.assertEqual(names[0], "علی محمدی")

    def test_person_detail_counts_and_sections(self):
        self.create_record_in_each_section("علی محمدی")
        person = Person.objects.get()
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        Photo.objects.create(
            photoset=photoset, original_name="a.png",
            file=SimpleUploadedFile("a.png", image_bytes(), content_type="image/png"),
        )
        response = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertEqual(response.status_code, 200)
        for title in ["اخطاریه‌ها", "استعلامات", "ساماب", "اقدامات قضایی", "آزادسازی", "تصاویر"]:
            self.assertContains(response, title)
        self.assertContains(response, "۱ مورد")
        self.assertContains(response, "۱ مجموعه")
        self.assertContains(response, "خروجی تصاویر (ZIP)")
        self.assertContains(response, "ساخت و ساز")

    def test_person_section_pages_show_only_that_person(self):
        self.create_record_in_each_section("علی محمدی")
        Announcement.objects.create(
            violator_name="حسن کریمی", date=date(2024, 2, 1), river="اروند", violation_type="کشت در بستر سیلابی"
        )
        person = Person.objects.get(full_name="علی محمدی")
        for key, title in [
            ("announcement", "اخطاریه‌ها"),
            ("inquiry", "استعلامات"),
            ("samab", "ساماب"),
            ("judicial", "اقدامات قضایی"),
            ("release", "آزادسازی"),
        ]:
            response = self.client.get(reverse("person_section", args=[person.pk, key]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, title)
            self.assertEqual(len(response.context["records"]), 1)
            self.assertContains(response, "علی محمدی")
            self.assertNotContains(response, "حسن کریمی")

        record = person.announcements.get()
        response = self.client.get(reverse("record_detail", args=["announcement", record.pk]))
        self.assertContains(response, reverse("persons_detail", args=[person.pk]))

    def test_person_section_export_contains_only_that_person(self):
        self.create_record_in_each_section("علی محمدی")
        Announcement.objects.create(
            violator_name="حسن کریمی", date=date(2024, 2, 1), river="اروند", violation_type="کشت در بستر سیلابی"
        )
        person = Person.objects.get(full_name="علی محمدی")
        response = self.client.get(reverse("person_export", args=[person.pk, "announcement"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("علی محمدی - اخطاریه‌ها.xlsx", unquote(response["Content-Disposition"]))
        workbook = load_workbook(io.BytesIO(response.content))
        values = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                values.append(row)
        flat = " ".join(str(cell) for row in values for cell in row if cell is not None)
        self.assertIn("علی محمدی", flat)
        self.assertNotIn("حسن کریمی", flat)

    def test_person_images_export_zip(self):
        person = Person.objects.create(full_name="علی محمدی")
        other = Person.objects.create(full_name="حسن کریمی")
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="روستای کوت نصار", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        Photo.objects.create(
            photoset=photoset, original_name="ali.png",
            file=SimpleUploadedFile("ali.png", image_bytes(), content_type="image/png"),
        )
        other_set = PhotoSet.objects.create(
            person=other, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        Photo.objects.create(
            photoset=other_set, original_name="hasan.png",
            file=SimpleUploadedFile("hasan.png", image_bytes(color="blue"), content_type="image/png"),
        )
        response = self.client.get(reverse("person_export", args=[person.pk, "images"]))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        self.assertIn("علی محمدی - تصاویر.zip", unquote(response["Content-Disposition"]))
        content = b"".join(response.streaming_content)
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(archive.namelist(), ["ali.png"])

    def test_failed_photoset_form_does_not_create_orphan_person(self):
        fake = SimpleUploadedFile("fake.png", b"not an image", content_type="image/png")
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(person="", person_name="شخص بی‌سابقه", person_create="1", images=[fake]),
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Person.objects.filter(full_name="شخص بی‌سابقه").count(), 0)
        self.assertEqual(PhotoSet.objects.count(), 0)

    def test_photoset_form_links_existing_similar_person_without_duplicate(self):
        existing = Person.objects.create(full_name="علی محمدی")
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(person="", person_name="علي محمدي", person_create="1", images=[image_file()]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Person.objects.count(), 1)
        photoset = PhotoSet.objects.get()
        self.assertEqual(photoset.person_id, existing.pk)
        # پیام اطلاع‌رسانی اتصال به شخص موجود
        detail = self.client.get(reverse("images_detail", args=[photoset.pk]))
        self.assertEqual(detail.status_code, 200)

    def test_photoset_form_can_select_existing_person(self):
        person = Person.objects.create(full_name="شخص انتخابی")
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                person=str(person.pk), person_name=person.full_name, person_create="",
                person_selected="1", images=[image_file()],
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PhotoSet.objects.get().person_id, person.pk)

    def test_record_form_selects_person_or_creates_new(self):
        person = Person.objects.create(full_name="شخص موجود")
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            {
                "person": str(person.pk),
                "violator_name": "",
                "date": "1403/05/12",
                "river": "کارون",
                "utm_x": "456789",
                "utm_y": "3456789",
                "region": "منطقه",
                "violation_type": "ساخت و ساز",
                "issuer_name": "صادرکننده",
                "archive_no": "A-1",
            },
        )
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(record.violator_name, "شخص موجود")
        self.assertEqual(record.person_id, person.pk)

        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            {
                "violator_name": "شخص جدید ثبت فرم",
                "person_create": "1",
                "date": "1403/05/13",
                "river": "کارون",
                "utm_x": "456789",
                "utm_y": "3456789",
                "violation_type": "ساخت و ساز",
            },
        )
        self.assertEqual(response.status_code, 302)
        new_person = Person.objects.get(full_name="شخص جدید ثبت فرم")
        self.assertEqual(Announcement.objects.filter(person=new_person).count(), 1)

    def test_person_create_duplicate_warning_and_confirm(self):
        Person.objects.create(full_name="علی محمدی")
        response = self.client.post(reverse("person_create"), {"full_name": "علي محمدي"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "شخصی با نام مشابه")
        self.assertEqual(Person.objects.count(), 1)

        response = self.client.post(
            reverse("person_create"), {"full_name": "علي محمدي", "confirm_duplicate": "on"}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Person.objects.count(), 2)

    def test_merge_persons_moves_all_records_and_keeps_files(self):
        source = Person.objects.create(full_name="علی محمودی")
        target = Person.objects.create(full_name="علی محمدی")
        announcement = Announcement.objects.create(
            violator_name="علی محمودی", date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        photoset = PhotoSet.objects.create(
            person=source, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        photo = Photo.objects.create(
            photoset=photoset, original_name="a.png",
            file=SimpleUploadedFile("a.png", image_bytes(), content_type="image/png"),
        )
        file_name = photo.file.name
        storage = photo.file.storage

        response = self.client.post(
            reverse("person_merge"), {"source": str(source.pk), "target": str(target.pk)}
        )
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Person.objects.filter(pk=source.pk).exists())
        target.refresh_from_db()
        announcement.refresh_from_db()
        photoset.refresh_from_db()
        self.assertEqual(announcement.person_id, target.pk)
        self.assertEqual(announcement.violator_name, "علی محمودی")
        self.assertEqual(photoset.person_id, target.pk)
        self.assertTrue(Photo.objects.filter(pk=photo.pk).exists())
        self.assertTrue(storage.exists(file_name))
        self.assertEqual(target.announcements.count(), 1)
        self.assertEqual(target.photo_sets.count(), 1)

    def test_delete_person_keeps_main_records_and_files(self):
        person = Person.objects.create(full_name="علی محمدی")
        announcement = Announcement.objects.create(
            violator_name="علی محمدی", date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        # کاربر عادی اجازه حذف شخص را ندارد
        response = self.client.post(reverse("person_delete", args=[person.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())

        self.client.force_login(self.manager)
        # تا وجود مجموعه تصاویر، حذف شخص مسدود است
        response = self.client.post(reverse("person_delete", args=[person.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())

        photoset.delete()
        response = self.client.post(reverse("person_delete", args=[person.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Person.objects.filter(pk=person.pk).exists())
        announcement.refresh_from_db()
        self.assertTrue(Announcement.objects.filter(pk=announcement.pk).exists())
        self.assertEqual(announcement.violator_name, "علی محمدی")
        self.assertIsNone(announcement.person_id)

    def test_persons_permissions(self):
        person = Person.objects.create(full_name="علی محمدی")
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("persons_list")).status_code, 403)
        self.assertEqual(self.client.get(reverse("persons_detail", args=[person.pk])).status_code, 403)

        self.client.force_login(self.viewer)
        self.assertEqual(self.client.get(reverse("persons_list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("person_create")).status_code, 403)
        response = self.client.post(reverse("person_create"), {"full_name": "شخص جدید"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.client.get(reverse("person_delete", args=[person.pk])).status_code, 403)

    def test_navigation_menu_shows_new_modules(self):
        self.client.force_login(self.manager)
        response = self.client.get(reverse("dashboard"))
        self.assertContains(response, reverse("images_list"))
        self.assertContains(response, reverse("persons_list"))
        self.client.force_login(self.outsider)
        response = self.client.get(reverse("dashboard"))
        self.assertNotContains(response, reverse("images_list"))
        self.assertNotContains(response, reverse("persons_list"))

    def test_migration_link_function_preserves_names_and_relinks(self):
        import importlib

        migration = importlib.import_module("apps.records.migrations.0004_persons_and_images")
        from django.apps import apps

        Announcement.objects.create(
            violator_name="علی محمدی", date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        Inquiry.objects.create(applicant_name="علی محمدی", date=date(2024, 1, 2), river="کارون")
        Person.objects.all().delete()
        Announcement.objects.update(person=None)
        Inquiry.objects.update(person=None)
        migration.link_existing_persons(apps, None)
        self.assertEqual(Person.objects.count(), 1)
        person = Person.objects.get()
        self.assertEqual(Announcement.objects.get().person_id, person.pk)
        self.assertEqual(Inquiry.objects.get().person_id, person.pk)
        self.assertEqual(Announcement.objects.get().violator_name, "علی محمدی")
        migration.unlink_existing_persons(apps, None)
        self.assertIsNone(Announcement.objects.get().person_id)
        self.assertEqual(Announcement.objects.get().violator_name, "علی محمدی")


class ImagesModuleFixesTests(BaseModuleTestCase):
    """تست اصلاحات فرم تصاویر (شخص اختیاری) و نمایش توضیحات کلی مجموعه."""

    def setUp(self):
        self.client.force_login(self.user)

    def test_create_photoset_without_person(self):
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                person="", person_name="", person_create="", person_selected="",
                images=[image_file()],
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset = PhotoSet.objects.get()
        self.assertIsNone(photoset.person_id)
        self.assertEqual(Person.objects.count(), 0)
        self.assertEqual(self.client.get(reverse("images_detail", args=[photoset.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("images_update", args=[photoset.pk])).status_code, 200)
        gallery = self.client.get(reverse("images_list"))
        self.assertContains(gallery, "بدون شخص")

    def test_create_photoset_form_uses_unified_autocomplete(self):
        response = self.client.get(reverse("images_create"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-person-autocomplete")
        self.assertContains(response, 'name="person_name"')
        self.assertContains(response, "js/person_autocomplete.js")
        self.assertNotContains(response, 'name="person_new"')
        self.assertNotContains(response, 'name="person" class=')

    def test_create_photoset_selects_existing_person_from_autocomplete(self):
        person = Person.objects.create(full_name="شخص بدون تکمیل")
        search = self.client.get(reverse("person_search"), {"q": "شخص بدون"})
        self.assertEqual(search.status_code, 200)
        payload = search.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["results"][0]["id"], person.pk)
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                person=str(person.pk), person_name=person.full_name,
                person_create="", person_selected="1", images=[image_file()],
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PhotoSet.objects.get().person_id, person.pk)

    def test_create_photoset_with_new_person(self):
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                person="", person_name="شخص جدید تصاویر", person_create="1",
                person_selected="", images=[image_file()],
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset = PhotoSet.objects.get()
        new_person = Person.objects.get(full_name="شخص جدید تصاویر")
        self.assertEqual(photoset.person_id, new_person.pk)

    def test_search_person_without_father_name_and_national_id(self):
        person = Person.objects.create(full_name="رضا بدون مشخصات")
        response = self.client.get(reverse("person_search"), {"q": "رضا"})
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual([item["id"] for item in results], [person.pk])
        self.assertEqual(results[0]["father_name"], "")
        self.assertEqual(results[0]["national_id_masked"], "")

    def test_edit_photoset_changes_person(self):
        old_person = Person.objects.create(full_name="شخص قبلی")
        new_person = Person.objects.create(full_name="شخص جدید")
        photoset = PhotoSet.objects.create(
            person=old_person, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        response = self.client.post(
            reverse("images_update", args=[photoset.pk]),
            self.photoset_payload(
                person=str(new_person.pk), person_name=new_person.full_name,
                person_create="", person_selected="1",
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset.refresh_from_db()
        self.assertEqual(photoset.person_id, new_person.pk)
        self.assertTrue(Person.objects.filter(pk=old_person.pk).exists())

    def test_edit_photoset_clears_person_without_touching_other_records(self):
        person = Person.objects.create(full_name="شخص دارای سابقه")
        announcement = Announcement.objects.create(
            person=person, violator_name="شخص دارای سابقه", date=date(2024, 1, 1),
            river="کارون", violation_type="ساخت و ساز",
        )
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        response = self.client.post(
            reverse("images_update", args=[photoset.pk]),
            self.photoset_payload(
                person="", person_name="", person_create="", person_selected="",
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset.refresh_from_db()
        self.assertIsNone(photoset.person_id)
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())
        announcement.refresh_from_db()
        self.assertEqual(announcement.person_id, person.pk)
        self.assertEqual(announcement.violator_name, "شخص دارای سابقه")
        self.assertEqual(self.client.get(reverse("images_detail", args=[photoset.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("images_list")).status_code, 200)

    def test_gallery_and_person_detail_show_photoset_description(self):
        person = Person.objects.create(full_name="علی محمدی")
        long_text = "تصاویر قبل از آزادسازی " + "وضعیت نهر و بستر رودخانه " * 12
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز",
            date=date(2024, 1, 1), description=long_text,
        )
        gallery = self.client.get(reverse("images_list"))
        self.assertEqual(gallery.status_code, 200)
        self.assertContains(gallery, "gallery-set-desc")
        self.assertContains(gallery, "تصاویر قبل از آزادسازی")
        detail = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertEqual(detail.status_code, 200)
        self.assertContains(detail, "gallery-set-desc")
        self.assertContains(detail, "تصاویر قبل از آزادسازی")
        set_detail = self.client.get(reverse("images_detail", args=[photoset.pk]))
        self.assertContains(set_detail, "تصاویر قبل از آزادسازی")

    def test_empty_description_does_not_render_description_block(self):
        person = Person.objects.create(full_name="علی محمدی")
        PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز",
            date=date(2024, 1, 1), description="",
        )
        gallery = self.client.get(reverse("images_list"))
        self.assertNotContains(gallery, "gallery-set-desc")
        detail = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertNotContains(detail, "gallery-set-desc")

    def test_update_description_reflects_in_gallery_and_person_detail(self):
        person = Person.objects.create(full_name="علی محمدی")
        photoset = PhotoSet.objects.create(
            person=person, river="کارون", region="منطقه", subject="ساخت و ساز",
            date=date(2024, 1, 1), description="توضیح قبلی",
        )
        response = self.client.post(
            reverse("images_update", args=[photoset.pk]),
            self.photoset_payload(
                person=str(person.pk), person_name=person.full_name,
                person_create="", person_selected="1", description="تصاویر بعد از آزادسازی",
            ),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PhotoSet.objects.get(pk=photoset.pk).description, "تصاویر بعد از آزادسازی")
        gallery = self.client.get(reverse("images_list"))
        self.assertContains(gallery, "تصاویر بعد از آزادسازی")
        self.assertNotContains(gallery, "توضیح قبلی")
        detail = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertContains(detail, "تصاویر بعد از آزادسازی")
        self.assertNotContains(detail, "توضیح قبلی")

    def test_photo_description_stays_independent_from_photoset_description(self):
        person = Person.objects.create(full_name="علی محمدی")
        response = self.client.post(
            reverse("images_create"),
            self.photoset_payload(
                person=str(person.pk), person_name=person.full_name,
                person_create="", person_selected="1", description="توضیحات کلی مجموعه",
                images=[image_file()], image_descriptions=["توضیح اختصاصی یک عکس"],
            ),
        )
        self.assertEqual(response.status_code, 302)
        photoset = PhotoSet.objects.get()
        photo = photoset.photos.get()
        self.assertEqual(photoset.description, "توضیحات کلی مجموعه")
        self.assertEqual(photo.description, "توضیح اختصاصی یک عکس")
        gallery = self.client.get(reverse("images_list"))
        self.assertContains(gallery, "توضیحات کلی مجموعه")
        self.assertNotContains(gallery, "توضیح اختصاصی یک عکس")
        detail = self.client.get(reverse("images_detail", args=[photoset.pk]))
        self.assertContains(detail, "توضیحات کلی مجموعه")
        self.assertContains(detail, "توضیح اختصاصی یک عکس")
