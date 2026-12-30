"""تست‌های مدیریت فایل‌های پیوست پرونده اشخاص و خروجی ZIP آن‌ها."""
from __future__ import annotations

import io
import os
import shutil
import tempfile
import zipfile
from datetime import date
from urllib.parse import unquote

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User

from .models import Announcement, Person, PersonFile
from .person_archive import REPORT_FILE
from .person_files import save_person_file

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-test-person-files-")

DWG_BYTES = b"AC1027" + b"\x00" * 120
DXF_BYTES = b"0\nSECTION\n2\nHEADER\n0\nENDSEC\n0\nEOF\n"
KMZ_BYTES = b"PK\x03\x04" + b"\x00" * 120
KML_BYTES = b'<?xml version="1.0" encoding="UTF-8"?><kml xmlns="http://www.opengis.net/kml/2.2"><Document/></kml>'
PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 60
DOCX_BYTES = b"PK\x03\x04" + b"\x00" * 120


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)


def upload(name: str, content: bytes, content_type: str = "application/octet-stream"):
    return SimpleUploadedFile(name, content, content_type=content_type)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class PersonFileTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="pf_manager",
            password="ManagerPass123",
            role=User.Role.MANAGER,
            full_name="مدیر فایل‌ها",
        )
        cls.editor = User.objects.create_user(
            username="pf_editor",
            password="EditorPass123",
            role=User.Role.USER,
            full_name="کاربر ویرایشگر",
            allowed_sections=["persons"],
            can_edit=True,
        )
        cls.viewer = User.objects.create_user(
            username="pf_viewer",
            password="ViewerPass123",
            role=User.Role.USER,
            full_name="کاربر بیننده",
            allowed_sections=["persons", "images"],
            can_edit=False,
        )
        cls.outsider = User.objects.create_user(
            username="pf_outsider",
            password="OutsiderPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
        )

    def setUp(self):
        self.client.force_login(self.editor)

    def make_person(self, name="فاضل قیم"):
        return Person.objects.create(full_name=name)

    def add_file(self, person, name="file.pdf", content=PDF_BYTES, description="", user=None):
        return save_person_file(
            person, upload(name, content), description, user or self.manager
        )

    def post_create(self, name, files, descriptions=None, extra=None):
        data = {"full_name": name}
        if files is not None:
            data["person_files"] = files
        if descriptions is not None:
            data["file_descriptions"] = descriptions
        if extra:
            data.update(extra)
        return self.client.post(reverse("person_create"), data)

    def post_update(self, person, files=None, descriptions=None, remove_ids=None, extra=None):
        data = {"full_name": person.full_name}
        if files is not None:
            data["person_files"] = files
        if descriptions is not None:
            data["file_descriptions"] = descriptions
        if remove_ids is not None:
            data["remove_person_files"] = [str(pk) for pk in remove_ids]
        if extra:
            data.update(extra)
        return self.client.post(reverse("person_update", args=[person.pk]), data)

    def zip_entries(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        content = b"".join(response.streaming_content)
        archive = zipfile.ZipFile(io.BytesIO(content))
        self.addCleanup(archive.close)
        return archive


class PersonFileCreateUpdateTests(PersonFileTestBase):
    def test_create_person_with_multiple_files_and_independent_descriptions(self):
        response = self.post_create(
            "شخص چندفایلی",
            [
                upload("نقشه.DWG", DWG_BYTES),
                upload("مسیر.KMZ", KMZ_BYTES),
                upload("گزارش.pdf", PDF_BYTES, "application/pdf"),
            ],
            ["توضیح نقشه اتوکد", "توضیح شبکه", "توضیح گزارش"],
        )
        self.assertEqual(response.status_code, 302)
        person = Person.objects.get(full_name="شخص چندفایلی")
        files = list(person.files.order_by("id"))
        self.assertEqual(len(files), 3)
        self.assertEqual([f.category for f in files], ["autocad", "google_earth", "documents"])
        self.assertEqual(
            [f.description for f in files],
            ["توضیح نقشه اتوکد", "توضیح شبکه", "توضیح گزارش"],
        )
        self.assertEqual([f.original_name for f in files], ["نقشه.DWG", "مسیر.KMZ", "گزارش.pdf"])
        self.assertEqual([f.extension for f in files], ["dwg", "kmz", "pdf"])
        for item in files:
            self.assertEqual(item.uploaded_by, self.editor)
            self.assertTrue(item.file.storage.exists(item.file.name))
            self.assertNotIn("نقشه", item.file.name)
            self.assertNotIn("گزارش", item.file.name)

    def _media_snapshot(self):
        snapshot = set()
        for root, _dirs, names in os.walk(TEST_MEDIA_ROOT):
            for name in names:
                snapshot.add(os.path.relpath(os.path.join(root, name), TEST_MEDIA_ROOT))
        return snapshot

    def test_create_person_with_invalid_file_creates_no_person_and_no_orphan_file(self):
        before = Person.objects.count()
        before_files = self._media_snapshot()
        response = self.post_create(
            "شخص نامعتبر",
            [upload("valid.pdf", PDF_BYTES, "application/pdf"), upload("bad.exe", b"MZ" + b"\x00" * 30)],
            ["معتبر", "نامعتبر"],
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Person.objects.count(), before)
        self.assertEqual(PersonFile.objects.filter(person__full_name="شخص نامعتبر").count(), 0)
        self.assertEqual(self._media_snapshot(), before_files)
        self.assertContains(response, "مجاز نیست")

    def test_create_person_file_without_description_succeeds(self):
        response = self.post_create("بدون توضیح", [upload("a.pdf", PDF_BYTES, "application/pdf")], [""])
        self.assertEqual(response.status_code, 302)
        person = Person.objects.get(full_name="بدون توضیح")
        self.assertEqual(person.files.get().description, "")

    def test_edit_person_adds_file_without_removing_previous(self):
        person = self.make_person("فاضل قیم")
        old = self.add_file(person, "قدیمی.pdf", PDF_BYTES, "توضیح قبلی")
        old_name = old.file.name
        response = self.post_update(
            person,
            [upload("جدید.dxf", DXF_BYTES)],
            ["توضیح جدید"],
        )
        self.assertEqual(response.status_code, 302)
        files = list(person.files.order_by("id"))
        self.assertEqual(len(files), 2)
        self.assertEqual(files[0].pk, old.pk)
        self.assertEqual(files[0].original_name, "قدیمی.pdf")
        self.assertEqual(files[0].description, "توضیح قبلی")
        self.assertTrue(files[0].file.storage.exists(old_name))
        self.assertEqual(files[1].original_name, "جدید.dxf")
        self.assertEqual(files[1].category, "autocad")
        self.assertEqual(files[1].description, "توضیح جدید")

    def test_edit_person_requires_edit_permission(self):
        person = self.make_person("فاضل قیم")
        self.client.force_login(self.viewer)
        response = self.post_update(person, [upload("a.pdf", PDF_BYTES, "application/pdf")], [""])
        self.assertEqual(response.status_code, 403)
        self.assertEqual(person.files.count(), 0)

    def test_selective_delete_removes_record_and_physical_file_only(self):
        person = self.make_person("فاضل قیم")
        first = self.add_file(person, "اول.pdf", PDF_BYTES, "اول")
        second = self.add_file(person, "دوم.kmz", KMZ_BYTES, "دوم")
        first_path = first.file.name
        second_path = second.file.name
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post_update(person, remove_ids=[first.pk])
        self.assertEqual(response.status_code, 302)
        self.assertEqual(list(person.files.values_list("pk", flat=True)), [second.pk])
        storage = first.file.storage
        self.assertFalse(storage.exists(first_path))
        self.assertTrue(storage.exists(second_path))

    def test_cannot_delete_file_of_another_person_via_form(self):
        person = self.make_person("فاضل قیم")
        other = self.make_person("حسن کریمی")
        own = self.add_file(person, "خود.pdf", PDF_BYTES)
        foreign = self.add_file(other, "دیگری.pdf", PDF_BYTES)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post_update(person, remove_ids=[foreign.pk])
        self.assertEqual(response.status_code, 302)
        self.assertTrue(PersonFile.objects.filter(pk=foreign.pk).exists())
        self.assertEqual(own.person_id, person.pk)

    def test_category_is_computed_on_server_not_from_request(self):
        response = self.post_create(
            "دسته سرور",
            [upload("سند.pdf", PDF_BYTES, "application/pdf")],
            ["سند"],
            extra={"category": "autocad", "categories": "autocad"},
        )
        self.assertEqual(response.status_code, 302)
        item = Person.objects.get(full_name="دسته سرور").files.get()
        self.assertEqual(item.category, "documents")

    def test_file_size_limit_rejects_upload_and_rolls_back(self):
        before = Person.objects.count()
        with override_settings(MAX_PERSON_FILE_SIZE=100, MAX_PERSON_FILE_SIZE_MB=1):
            response = self.post_create(
                "شخص بزرگ",
                [upload("big.pdf", PDF_BYTES + b"0" * 200, "application/pdf")],
                ["بزرگ"],
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Person.objects.count(), before)
        self.assertEqual(PersonFile.objects.count(), 0)
        self.assertContains(response, "بیش از حد مجاز")

    def test_category_detection_for_all_formats(self):
        person = self.make_person("دسته‌ها")
        cases = [
            ("a.dwg", DWG_BYTES, "autocad"),
            ("b.dxf", DXF_BYTES, "autocad"),
            ("c.kmz", KMZ_BYTES, "google_earth"),
            ("d.kml", KML_BYTES, "google_earth"),
            ("e.pdf", PDF_BYTES, "documents"),
            ("f.docx", DOCX_BYTES, "documents"),
            ("g.png", PNG_BYTES, "documents"),
            ("h.txt", b"hello", "documents"),
        ]
        for name, content, expected in cases:
            item = self.add_file(person, name, content)
            self.assertEqual(item.category, expected, name)

    def test_uppercase_and_lowercase_extensions_are_accepted(self):
        person = self.make_person("پسوندها")
        for name, content, expected in [
            ("A.DWG", DWG_BYTES, "autocad"),
            ("b.dwg", DWG_BYTES, "autocad"),
            ("C.DXF", DXF_BYTES, "autocad"),
            ("d.DxF", DXF_BYTES, "autocad"),
            ("E.KMZ", KMZ_BYTES, "google_earth"),
            ("f.kmz", KMZ_BYTES, "google_earth"),
            ("G.KML", KML_BYTES, "google_earth"),
            ("h.PDF", PDF_BYTES, "documents"),
            ("I.JPG", b"\xff\xd8\xff" + b"\x00" * 20, "documents"),
        ]:
            item = self.add_file(person, name, content)
            self.assertEqual(item.category, expected, name)
            self.assertEqual(item.extension, name.rsplit(".", 1)[1].lower(), name)

    def test_invalid_missing_or_spoofed_extensions_are_rejected(self):
        from django.core.exceptions import ValidationError

        person = self.make_person("نامعتبر")
        bad_files = [
            upload("noext", b"hello"),
            upload(".dwg", DWG_BYTES),
            upload("bad.exe", b"MZ" + b"\x00" * 30),
            upload("fake.dwg", PDF_BYTES),
            upload("fake.kmz", b"not a zip at all"),
            upload("fake.pdf", b"not a pdf"),
            upload("empty.pdf", b""),
            upload("fake.kml", b"not xml"),
        ]
        for bad in bad_files:
            with self.assertRaises(ValidationError, msg=bad.name):
                self.add_file(person, bad.name, bad.read())
        self.assertEqual(person.files.count(), 0)


class PersonFileDisplayDownloadTests(PersonFileTestBase):
    def test_detail_shows_files_section_between_summary_and_images(self):
        person = self.make_person("فاضل قیم")
        item = self.add_file(person, "نقشه محدوده.dwg", DWG_BYTES, "توضیح نقشه")
        self.add_file(person, "گزارش.pdf", PDF_BYTES, "")
        self.add_file(person, "مسیر.kmz", KMZ_BYTES, "مسیر")
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertEqual(response.status_code, 200)
        html = response.content.decode("utf-8")
        summary_pos = html.index("خلاصه سوابق به تفکیک بخش")
        files_pos = html.index("فایل‌های پیوست پرونده شخص")
        images_pos = html.index("تصاویر مرتبط با این شخص")
        self.assertLess(summary_pos, files_pos)
        self.assertLess(files_pos, images_pos)
        self.assertContains(response, "نقشه محدوده.dwg")
        self.assertContains(response, "توضیح نقشه")
        self.assertContains(response, "فایل‌های اتوکد")
        self.assertContains(response, "Google Earth")
        self.assertContains(response, "سایر مستندات")
        self.assertContains(response, reverse("person_file_download", args=[person.pk, item.pk]))
        # مسیر ذخیره‌سازی داخلی نباید در HTML بیاید
        self.assertNotContains(response, item.file.name)
        self.assertNotContains(response, "person_files/")
        self.assertNotContains(response, "media/")

    def test_detail_empty_state_when_person_has_no_files(self):
        person = self.make_person("بدون فایل")
        response = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "فایل‌های پیوست پرونده شخص")
        self.assertContains(response, "فایلی برای این شخص ثبت نشده است.")

    def test_download_own_file_and_headers(self):
        person = self.make_person("فاضل قیم")
        item = self.add_file(person, "نقشه.pdf", PDF_BYTES, "نقشه")
        self.client.force_login(self.viewer)
        response = self.client.get(
            reverse("person_file_download", args=[person.pk, item.pk])
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), PDF_BYTES)
        disposition = response["Content-Disposition"]
        self.assertIn("attachment", disposition)
        self.assertIn(unquote(disposition).split("filename*=UTF-8''")[-1], unquote(disposition))
        self.assertIn("%D9%86%D9%82%D8%B4%D9%87.pdf", disposition)
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")
        self.assertNotContains(response, item.file.name)

    def test_download_of_other_person_file_with_changed_ids_is_blocked(self):
        person = self.make_person("فاضل قیم")
        other = self.make_person("حسن کریمی")
        foreign = self.add_file(other, "دیگری.pdf", PDF_BYTES)
        self.client.force_login(self.viewer)
        # تغییر شناسه شخص در URL
        response = self.client.get(
            reverse("person_file_download", args=[person.pk, foreign.pk])
        )
        self.assertEqual(response.status_code, 404)
        # تغییر شناسه فایل
        response = self.client.get(
            reverse("person_file_download", args=[person.pk, foreign.pk + 999])
        )
        self.assertEqual(response.status_code, 404)

    def test_download_requires_persons_access_and_login(self):
        person = self.make_person("فاضل قیم")
        item = self.add_file(person, "نقشه.pdf", PDF_BYTES)
        url = reverse("person_file_download", args=[person.pk, item.pk])
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])

    def test_download_missing_physical_file_returns_404(self):
        person = self.make_person("فاضل قیم")
        item = self.add_file(person, "مفقود.pdf", PDF_BYTES)
        item.file.storage.delete(item.file.name)
        response = self.client.get(
            reverse("person_file_download", args=[person.pk, item.pk])
        )
        self.assertEqual(response.status_code, 404)

    def test_original_name_path_traversal_is_sanitized(self):
        from .person_files import sanitize_original_name

        self.assertEqual(sanitize_original_name("../../etc/passwd.pdf"), "passwd.pdf")
        self.assertEqual(sanitize_original_name("..\\..\\win\\name.pdf"), "name.pdf")
        self.assertNotIn("/", sanitize_original_name("a/b/c.dwg"))


class PersonFileArchiveTests(PersonFileTestBase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.manager)

    def archive(self, person):
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        return self.zip_entries(response)

    def test_zip_creates_only_folders_with_files_and_category_correct(self):
        person = self.make_person("فاضل قیم")
        self.add_file(person, "a.dwg", DWG_BYTES, "نقشه محدوده")
        self.add_file(person, "b.pdf", PDF_BYTES, "گزارش بازدید")
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("فایلهای اتوکد/نقشه محدوده.dwg", names)
        self.assertIn("سایر مستندات/گزارش بازدید.pdf", names)
        self.assertFalse(any(name.startswith("فایلهای Google Earth/") for name in names))
        # هیچ پوشه خالی و هیچ رکورد بخشی ساخته نمی‌شود
        self.assertFalse(any(name.startswith("اخطاریه ها/") for name in names))
        self.assertFalse(any(name.startswith("تصاویر/") for name in names))
        self.assertEqual(archive.read("فایلهای اتوکد/نقشه محدوده.dwg"), DWG_BYTES)
        self.assertEqual(archive.read("سایر مستندات/گزارش بازدید.pdf"), PDF_BYTES)

    def test_zip_uses_description_names_and_preserves_extension(self):
        person = self.make_person("فاضل قیم")
        self.add_file(person, "x.DWG", DWG_BYTES, "نقشه محدوده تصرف")
        self.add_file(person, "y.DXF", DXF_BYTES, "نقشه بستر رودخانه")
        self.add_file(person, "z.KMZ", KMZ_BYTES, "محدوده اراضی متصرفی")
        self.add_file(person, "k.KML", KML_BYTES, "مسیر رودخانه")
        self.add_file(person, "p.PDF", PDF_BYTES, "گزارش بازدید")
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("فایلهای اتوکد/نقشه محدوده تصرف.dwg", names)
        self.assertIn("فایلهای اتوکد/نقشه بستر رودخانه.dxf", names)
        self.assertIn("فایلهای Google Earth/محدوده اراضی متصرفی.kmz", names)
        self.assertIn("فایلهای Google Earth/مسیر رودخانه.kml", names)
        self.assertIn("سایر مستندات/گزارش بازدید.pdf", names)

    def test_zip_auto_names_without_description_are_numbered_per_category(self):
        person = self.make_person("فاضل قیم")
        self.add_file(person, "a.dwg", DWG_BYTES, "")
        self.add_file(person, "b.dwg", DWG_BYTES, "   ")
        self.add_file(person, "c.kmz", KMZ_BYTES, "")
        self.add_file(person, "d.pdf", PDF_BYTES, "")
        self.add_file(person, "e.pdf", PDF_BYTES, None)
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("فایلهای اتوکد/فایل اتوکد ۱.dwg", names)
        self.assertIn("فایلهای اتوکد/فایل اتوکد ۲.dwg", names)
        self.assertIn("فایلهای Google Earth/فایل Google Earth ۱.kmz", names)
        self.assertIn("سایر مستندات/سایر مستندات ۱.pdf", names)
        self.assertIn("سایر مستندات/سایر مستندات ۲.pdf", names)

    def test_zip_duplicate_descriptions_get_unique_suffix(self):
        person = self.make_person("فاضل قیم")
        self.add_file(person, "a.dwg", DWG_BYTES, "نقشه محدوده")
        self.add_file(person, "b.dwg", DWG_BYTES, "نقشه محدوده")
        # توضیحات یکسان با پسوند متفاوت نیاز به تغییر نام ندارد
        self.add_file(person, "c.dxf", DXF_BYTES, "نقشه محدوده")
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("فایلهای اتوکد/نقشه محدوده.dwg", names)
        self.assertIn("فایلهای اتوکد/نقشه محدوده (2).dwg", names)
        self.assertIn("فایلهای اتوکد/نقشه محدوده.dxf", names)

    def test_zip_does_not_include_other_person_files(self):
        person = self.make_person("فاضل قیم")
        other = self.make_person("حسن کریمی")
        self.add_file(person, "خود.pdf", PDF_BYTES, "فایل خودم")
        self.add_file(other, "دیگری.pdf", PDF_BYTES, "فایل دیگری")
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("سایر مستندات/فایل خودم.pdf", names)
        self.assertFalse(any("فایل دیگری" in name for name in names))
        self.assertFalse(any("دیگری.pdf" in name for name in names))

    def test_zip_is_read_only_and_preserves_files_and_database(self):
        person = self.make_person("فاضل قیم")
        announcement = Announcement.objects.create(
            violator_name="فاضل قیم",
            date=date(2024, 5, 1),
            river="کارون",
            violation_type="ساخت و ساز",
        )
        item = self.add_file(person, "نقشه.dwg", DWG_BYTES, "نقشه اصلی")
        stored_name = item.file.name
        storage = item.file.storage
        with item.file.open("rb") as handle:
            original_content = handle.read()
        state_before = {
            "person": Person.objects.count(),
            "files": PersonFile.objects.count(),
            "announcements": Announcement.objects.count(),
            "file_name": PersonFile.objects.get(pk=item.pk).file.name,
            "person_id": PersonFile.objects.get(pk=item.pk).person_id,
        }
        archive = self.archive(person)
        self.assertTrue(archive.namelist())
        state_after = {
            "person": Person.objects.count(),
            "files": PersonFile.objects.count(),
            "announcements": Announcement.objects.count(),
            "file_name": PersonFile.objects.get(pk=item.pk).file.name,
            "person_id": PersonFile.objects.get(pk=item.pk).person_id,
        }
        self.assertEqual(state_before, state_after)
        self.assertTrue(storage.exists(stored_name))
        with item.file.open("rb") as handle:
            self.assertEqual(handle.read(), original_content)
        self.assertEqual(announcement.person_id, person.pk)

    def test_zip_filename_safety_and_persian_compatibility(self):
        person = self.make_person("فاضل قیم")
        self.add_file(person, "safe.pdf", PDF_BYTES, '../..\\bad:name*?"><|/evil')
        self.add_file(person, "dup.pdf", PDF_BYTES, '../..\\bad:name*?"><|/evil')
        archive = self.archive(person)
        names = archive.namelist()
        self.assertTrue(any(name.startswith("سایر مستندات/") for name in names))
        for name in names:
            self.assertNotIn("..", name)
            self.assertNotIn("\\", name)
            self.assertFalse(name.startswith("/"))
            self.assertNotIn(":", name)
            self.assertNotIn("*", name)
            self.assertNotIn("?", name)
            self.assertNotIn('"', name)
            self.assertNotIn("<", name)
            self.assertNotIn(">", name)
            self.assertNotIn("|", name)
        self.assertEqual(len([n for n in names if n.startswith("سایر مستندات/")]), 2)

    def test_person_with_only_files_gets_zip_and_detail_button(self):
        person = self.make_person("فقط فایل")
        self.add_file(person, "a.pdf", PDF_BYTES, "گزارش")
        detail = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertContains(detail, "دریافت خروجی کامل پرونده شخص (ZIP)")
        archive = self.archive(person)
        self.assertIn("سایر مستندات/گزارش.pdf", archive.namelist())
        self.assertFalse(any(name == REPORT_FILE for name in archive.namelist()))

    def test_missing_person_file_is_reported_and_zip_continues(self):
        person = self.make_person("فاضل قیم")
        missing = self.add_file(person, "مفقود.pdf", PDF_BYTES, "گزارش مفقود")
        self.add_file(person, "موجود.pdf", PDF_BYTES, "گزارش موجود")
        missing.file.storage.delete(missing.file.name)
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("سایر مستندات/گزارش موجود.pdf", names)
        self.assertFalse(any("گزارش مفقود" in name for name in names))
        self.assertIn(REPORT_FILE, names)
        report = archive.read(REPORT_FILE).decode("utf-8-sig")
        self.assertIn("مفقود.pdf", report)
        self.assertIn("فاضل قیم", report)

    def test_zip_respects_export_audit_and_keeps_existing_structure(self):
        person = self.make_person("فاضل قیم")
        Announcement.objects.create(
            violator_name="فاضل قیم", date=date(2024, 5, 1), river="کارون", violation_type="ساخت و ساز"
        )
        self.add_file(person, "a.dwg", DWG_BYTES, "نقشه")
        archive = self.archive(person)
        names = archive.namelist()
        self.assertIn("اخطاریه ها/فاضل قیم - اخطاریه ها.xlsx", names)
        self.assertIn("فایلهای اتوکد/نقشه.dwg", names)
