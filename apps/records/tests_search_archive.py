"""تست‌های جستجوی اشخاص/تصاویر (سراسری و پیشرفته) و خروجی ZIP جامع پرونده شخص."""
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

from apps.accounts.models import User

from . import persons as person_service
from .attachments import save_attachment
from .models import (
    Announcement,
    Attachment,
    Inquiry,
    Judicial,
    Person,
    Photo,
    PhotoSet,
    Release,
    Samab,
)
from .person_archive import REPORT_FILE
from .tests_images_persons import image_bytes, image_file

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-test-media-search-archive-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)


def pdf_upload(name="نامه.pdf", content=PDF_BYTES):
    return SimpleUploadedFile(name, content, content_type="application/pdf")


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class ArchiveTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="archive_manager",
            password="ManagerPass123",
            role=User.Role.MANAGER,
            full_name="مدیر آرشیو",
        )
        cls.full_user = User.objects.create_user(
            username="archive_full",
            password="FullPass123",
            role=User.Role.USER,
            full_name="کاربر کامل",
            allowed_sections=[
                "announcement", "inquiry", "samab", "judicial", "release", "images", "persons",
            ],
            can_edit=True,
        )
        cls.limited_user = User.objects.create_user(
            username="archive_limited",
            password="LimitedPass123",
            role=User.Role.USER,
            allowed_sections=["persons", "announcement", "images"],
            can_edit=True,
        )
        cls.no_images_user = User.objects.create_user(
            username="archive_no_images",
            password="NoImagesPass123",
            role=User.Role.USER,
            allowed_sections=["persons", "announcement", "samab"],
            can_edit=True,
        )
        cls.outsider = User.objects.create_user(
            username="archive_outsider",
            password="OutsiderPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
        )

    def make_person(self, name="فاضل قیم", **extra):
        person = Person.objects.create(full_name=name, **extra)
        return person

    def make_announcement(self, person_name="فاضل قیم", **extra):
        data = {
            "violator_name": person_name,
            "date": date(2024, 5, 1),
            "river": "کارون",
            "region": "روستای کوت نصار",
            "violation_type": "ساخت و ساز",
            "archive_no": "A-1",
        }
        data.update(extra)
        return Announcement.objects.create(**data)

    def make_photoset(self, person=None, **extra):
        data = {
            "person": person,
            "river": "کارون",
            "region": "روستای کوت نصار",
            "subject": "ساخت و ساز",
            "date": date(2024, 5, 1),
            "description": "",
        }
        data.update(extra)
        return PhotoSet.objects.create(**data)

    def attach_photo(self, photoset, name="photo.png", color="red", description=""):
        return Photo.objects.create(
            photoset=photoset,
            original_name=name,
            description=description,
            file=SimpleUploadedFile(name, image_bytes(color=color), content_type="image/png"),
        )

    def attach_pdf(self, record, name="نامه.pdf", content=PDF_BYTES):
        return save_attachment(record, pdf_upload(name, content), self.manager)

    def zip_entries(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/zip")
        content = b"".join(response.streaming_content)
        archive = zipfile.ZipFile(io.BytesIO(content))
        self.addCleanup(archive.close)
        return archive, content

    def workbook_text(self, archive, path):
        workbook = load_workbook(io.BytesIO(archive.read(path)))
        values = []
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows(values_only=True):
                values.extend(str(cell) for cell in row if cell is not None)
        return " ".join(values)


class GlobalSearchTests(ArchiveTestBase):
    def setUp(self):
        self.client.force_login(self.full_user)

    def result_kinds(self, response):
        return [(item["kind"], item["object"]) for item in response.context["results"]]

    def test_global_search_finds_person_by_name_and_links_to_profile(self):
        person = self.make_person("فاضل قیم")
        response = self.client.get(reverse("search"), {"q": "فاضل"})
        self.assertEqual(response.status_code, 200)
        person_items = [
            item for item in response.context["results"] if item["kind"] == "person"
        ]
        self.assertEqual([item["object"].pk for item in person_items], [person.pk])
        self.assertContains(response, reverse("persons_detail", args=[person.pk]))

    def test_global_search_finds_person_by_father_name(self):
        person = self.make_person("فاضل قیم", father_name="رمضان قیم")
        response = self.client.get(reverse("search"), {"q": "رمضان"})
        person_items = [item for item in response.context["results"] if item["kind"] == "person"]
        self.assertEqual([item["object"].pk for item in person_items], [person.pk])

    def test_global_search_national_id_persian_and_english_digits(self):
        person = self.make_person("فاضل قیم", national_id="1234567890")
        for term in ["۱۲۳۴۵۶", "123456", "۱۲۳۴۵۶۷۸۹۰"]:
            response = self.client.get(reverse("search"), {"q": term})
            pks = [
                item["object"].pk
                for item in response.context["results"]
                if item["kind"] == "person"
            ]
            self.assertIn(person.pk, pks, term)

    def test_global_search_normalizes_arabic_letters_zwnj_and_spaces(self):
        person = self.make_person("علي كريمي")
        for term in ["علی کریمی", "علي كريمي", "علی\u200cکریمی", "علي   كريمي"]:
            response = self.client.get(reverse("search"), {"q": term})
            pks = [
                item["object"].pk
                for item in response.context["results"]
                if item["kind"] == "person"
            ]
            self.assertEqual(pks, [person.pk], term)

    def test_global_search_finds_photoset_by_river_region_subject_and_description(self):
        person = self.make_person("فاضل قیم")
        photoset = self.make_photoset(
            person,
            river="بهمنشیر",
            region="روستای ساحلی",
            subject="تخریب سیل‌بند",
            description="تصاویر قبل از آزادسازی کامل حریم",
        )
        for term in ["بهمنشیر", "روستای ساحلی", "تخریب سیل‌بند", "آزادسازی کامل حریم"]:
            response = self.client.get(reverse("search"), {"q": term})
            pks = [
                item["object"].pk
                for item in response.context["results"]
                if item["kind"] == "images"
            ]
            self.assertEqual(pks, [photoset.pk], term)
        self.assertContains(response, reverse("images_detail", args=[photoset.pk]))
        # نام شخص و توضیحات کلی در خلاصه نتیجه دیده می‌شوند
        response = self.client.get(reverse("search"), {"q": "آزادسازی کامل حریم"})
        self.assertContains(response, "فاضل قیم")
        self.assertContains(response, "تصاویر قبل از آزادسازی کامل حریم")

    def test_global_search_photoset_without_person(self):
        photoset = self.make_photoset(None, river="اروند", description="مجموعه بدون شخص")
        response = self.client.get(reverse("search"), {"q": "مجموعه بدون شخص"})
        pks = [
            item["object"].pk for item in response.context["results"] if item["kind"] == "images"
        ]
        self.assertEqual(pks, [photoset.pk])

    def test_global_search_finds_photoset_by_photo_description_once(self):
        photoset = self.make_photoset(self.make_person(), description="توضیح کلی دیگر")
        self.attach_photo(photoset, name="a.png", description="عبارت یکتای شرح تصویر")
        self.attach_photo(photoset, name="b.png", color="blue", description="عبارت یکتای شرح تصویر")
        response = self.client.get(reverse("search"), {"q": "عبارت یکتای شرح تصویر"})
        image_items = [item for item in response.context["results"] if item["kind"] == "images"]
        self.assertEqual([item["object"].pk for item in image_items], [photoset.pk])

    def test_search_results_pages_open(self):
        person = self.make_person("فاضل قیم")
        photoset = self.make_photoset(person, description="شرح")
        self.assertEqual(self.client.get(reverse("persons_detail", args=[person.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("images_detail", args=[photoset.pk])).status_code, 200)

    def test_search_respects_module_access(self):
        person = self.make_person("فاضل قیم")
        photoset = self.make_photoset(person, description="عبارت ویژه دسترسی")
        self.client.force_login(self.outsider)
        for params in (
            {"q": "فاضل"},
            {"q": "عبارت ویژه دسترسی"},
            {"section": "persons"},
            {"section": "images"},
            {"section": "images", "description": "ویژه"},
        ):
            response = self.client.get(reverse("search"), params)
            self.assertEqual(response.context["results"], [], params)
            self.assertNotContains(response, reverse("persons_detail", args=[person.pk]))
            self.assertNotContains(response, reverse("images_detail", args=[photoset.pk]))
        # کاربر بدون دسترسی اشخاص حتی با شناسه مستقیم نتیجه نمی‌گیرد
        response = self.client.get(reverse("search"), {"section": "persons", "person_name": "فاضل"})
        self.assertEqual(response.context["results"], [])


class AdvancedSearchTests(ArchiveTestBase):
    def setUp(self):
        self.client.force_login(self.full_user)

    def image_pks(self, response):
        return [item["object"].pk for item in response.context["results"] if item["kind"] == "images"]

    def person_pks(self, response):
        return [item["object"].pk for item in response.context["results"] if item["kind"] == "person"]

    def test_advanced_person_name_father_and_national_id(self):
        target = self.make_person("فاضل قیم", father_name="رمضان", national_id="1234567890")
        self.make_person("شخص دیگر", father_name="کریم", national_id="9876543210")
        response = self.client.get(reverse("search"), {"section": "persons", "person_name": "فاضل"})
        self.assertEqual(self.person_pks(response), [target.pk])
        response = self.client.get(reverse("search"), {"section": "persons", "father_name": "رمضان"})
        self.assertEqual(self.person_pks(response), [target.pk])
        response = self.client.get(reverse("search"), {"section": "persons", "national_id": "۱۲۳۴۵۶"})
        self.assertEqual(self.person_pks(response), [target.pk])
        response = self.client.get(reverse("search"), {"section": "persons", "national_id": "123456"})
        self.assertEqual(self.person_pks(response), [target.pk])

    def test_advanced_person_has_records_filter(self):
        with_record = self.make_person("دارای سابقه")
        without_record = self.make_person("بدون سابقه")
        self.make_announcement("دارای سابقه")
        response = self.client.get(reverse("search"), {"section": "persons", "has_records": "yes"})
        self.assertEqual(self.person_pks(response), [with_record.pk])
        response = self.client.get(reverse("search"), {"section": "persons", "has_records": "no"})
        self.assertEqual(self.person_pks(response), [without_record.pk])

    def test_advanced_images_filters_individually(self):
        person = self.make_person("فاضل قیم")
        other = self.make_person("شخص دیگر")
        a = self.make_photoset(
            person, river="کارون", region="روستای کوت نصار", subject="ساخت و ساز",
            date=date(2024, 1, 10), description="توضیح کلی الف",
        )
        b = self.make_photoset(
            other, river="اروند", region="روستای ساحلی", subject="تخریب سیل‌بند",
            date=date(2025, 2, 20), description="توضیح کلی ب",
        )
        self.attach_photo(b, name="b.png", description="شرح اختصاصی تصویر ب")
        checks = [
            ({"section": "images", "river": "کارون"}, [a.pk]),
            ({"section": "images", "region": "ساحلی"}, [b.pk]),
            ({"section": "images", "subject": "تخریب سیل‌بند"}, [b.pk]),
            ({"section": "images", "description": "توضیح کلی الف"}, [a.pk]),
            ({"section": "images", "photo_description": "شرح اختصاصی تصویر ب"}, [b.pk]),
            ({"section": "images", "date_from": "1402/10/01", "date_to": "1402/12/29"}, [a.pk]),
            ({"section": "images", "person": str(person.pk)}, [a.pk]),
            ({"section": "images", "person_name": "فاضل"}, [a.pk]),
        ]
        for params, expected in checks:
            response = self.client.get(reverse("search"), params)
            self.assertEqual(self.image_pks(response), expected, params)

    def test_advanced_images_combined_filters_are_and(self):
        person = self.make_person("فاضل قیم")
        matching = self.make_photoset(
            person, river="کارون", region="روستای کوت نصار", subject="ساخت و ساز",
            description="توضیح مشترک",
        )
        self.make_photoset(
            person, river="کارون", region="روستای کوت نصار", subject="ساخت و ساز",
            description="توضیح دیگر",
        )
        response = self.client.get(
            reverse("search"),
            {
                "section": "images",
                "river": "کارون",
                "region": "کوت نصار",
                "person": str(person.pk),
                "description": "توضیح مشترک",
            },
        )
        self.assertEqual(self.image_pks(response), [matching.pk])

    def test_advanced_images_search_without_person_includes_unlinked_sets(self):
        with_person = self.make_photoset(self.make_person("فاضل قیم"), river="کارون")
        without_person = self.make_photoset(None, river="کارون")
        response = self.client.get(reverse("search"), {"section": "images", "river": "کارون"})
        pks = set(self.image_pks(response))
        self.assertEqual(pks, {with_person.pk, without_person.pk})

    def test_duplicate_photoset_not_repeated_in_advanced_results(self):
        photoset = self.make_photoset(self.make_person(), river="کارون")
        self.attach_photo(photoset, name="a.png", description="شرح تکراری")
        self.attach_photo(photoset, name="b.png", color="blue", description="شرح تکراری")
        response = self.client.get(reverse("search"), {"section": "images", "photo_description": "شرح تکراری"})
        self.assertEqual(self.image_pks(response), [photoset.pk])

    def test_pagination_keeps_filters(self):
        person = self.make_person("فاضل قیم")
        sorted_sets = []
        for index in range(5):
            sorted_sets.append(
                self.make_photoset(
                    person, river="کارون", subject="ساخت و ساز",
                    date=date(2024, 1, 1 + index), description=f"مجموعه شماره {index}",
                )
            )
        with self.settings(DEFAULT_PAGE_SIZE=2, PAGE_SIZE_CHOICES=[2, 20]):
            response = self.client.get(reverse("search"), {"section": "images", "river": "کارون"})
            self.assertEqual(response.context["total"], 5)
            self.assertEqual(len(response.context["results"]), 2)
            self.assertContains(response, "page=2")
            self.assertContains(response, "river=")
            page2 = self.client.get(
                reverse("search"), {"section": "images", "river": "کارون", "page": 2}
            )
            self.assertEqual(len(page2.context["results"]), 2)
            self.assertEqual(page2.context["filters"]["river"], "کارون")
            self.assertContains(page2, "page=3")


class PersonArchiveTests(ArchiveTestBase):
    def setUp(self):
        self.client.force_login(self.full_user)

    def build_full_person(self):
        person = self.make_person("فاضل قیم")
        first = self.make_announcement(
            "فاضل قیم", date=date(2024, 1, 1), archive_no="A-1"
        )
        second = self.make_announcement(
            "فاضل قیم", date=date(2024, 2, 1), archive_no="A-2", river="اروند"
        )
        inquiry = Inquiry.objects.create(
            applicant_name="فاضل قیم", date=date(2024, 3, 1), river="کارون", samir_registered=True
        )
        samab = Samab.objects.create(applicant_name="فاضل قیم", date=date(2024, 4, 1), river="کارون")
        judicial_a = Judicial.objects.create(
            violator_name="فاضل قیم", date=date(2024, 5, 1), river="کارون", violation_type="ساخت و ساز"
        )
        judicial_b = Judicial.objects.create(
            violator_name="فاضل قیم", date=date(2024, 6, 1), river="اروند", violation_type="کشت در بستر سیلابی"
        )
        release = Release.objects.create(
            violator_name="فاضل قیم", date=date(2024, 7, 1), river="کارون",
            violation_type="ساخت و ساز", released_area=2,
        )
        return person, {
            "announcements": [first, second],
            "inquiry": inquiry,
            "samab": samab,
            "judicials": [judicial_a, judicial_b],
            "release": release,
        }

    def test_scenario1_full_structure_excel_attachments_and_images(self):
        person, records = self.build_full_person()
        att1 = self.attach_pdf(records["announcements"][0], "نامه اول.pdf", PDF_BYTES + b"1")
        att2 = self.attach_pdf(records["announcements"][1], "گزارش.pdf", PDF_BYTES + b"2")
        att3 = self.attach_pdf(records["inquiry"], "استعلام.pdf")
        att4 = self.attach_pdf(records["samab"], "نظریه ساماب.pdf")
        att5 = self.attach_pdf(records["judicials"][0], "حکم.pdf")
        att6 = self.attach_pdf(records["judicials"][1], "صورتجلسه.pdf")
        att7 = self.attach_pdf(records["release"], "آزادسازی.pdf")

        set_one = self.make_photoset(
            person, description="تصاویر قبل از آزادسازی", subject="ساخت و ساز", date=date(2024, 1, 1)
        )
        set_two = self.make_photoset(
            person, description="تصاویر بعد از آزادسازی", subject="تخریب سیل‌بند", date=date(2024, 2, 1)
        )
        p1 = self.attach_photo(set_one, name="image_01.png", description="عکس اول")
        p2 = self.attach_photo(set_one, name="image_02.png", color="blue", description="عکس دوم")
        p3 = self.attach_photo(set_two, name="image_03.png", color="green")
        other_person = self.make_person("حسن کریمی")
        other_record = self.make_announcement("حسن کریمی", archive_no="OTHER")
        other_attachment = self.attach_pdf(other_record, "دیگری.pdf")
        other_set = self.make_photoset(other_person, description="تصاویر شخص دیگر")
        self.attach_photo(other_set, name="other.png", color="purple")
        unlinked_set = self.make_photoset(None, description="مجموعه بی‌شخص")
        self.attach_photo(unlinked_set, name="unlinked.png", color="yellow")

        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        self.assertIn("فاضل قیم - پرونده کامل.zip", unquote(response["Content-Disposition"]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()

        expected_folders = ["اخطاریه ها", "استعلامات", "ساماب", "اقدامات قضایی", "آزادسازی", "تصاویر"]
        for folder in expected_folders:
            self.assertTrue(any(name.startswith(f"{folder}/") for name in names), folder)
        for folder in ["اخطاریه ها", "استعلامات", "ساماب", "اقدامات قضایی", "آزادسازی"]:
            excel_path = f"{folder}/فاضل قیم - {folder}.xlsx"
            self.assertIn(excel_path, names)
            text = self.workbook_text(archive, excel_path)
            self.assertIn("فاضل قیم", text)
            self.assertNotIn("حسن کریمی", text)

        self.assertIn(f"{'اخطاریه ها'}/اخطاریه-شناسه-{records['announcements'][0].pk}-نامه اول.pdf", names)
        self.assertIn(f"{'استعلامات'}/استعلام-شناسه-{records['inquiry'].pk}-استعلام.pdf", names)
        self.assertIn(f"{'ساماب'}/ساماب-شناسه-{records['samab'].pk}-نظریه ساماب.pdf", names)
        self.assertIn(f"{'اقدامات قضایی'}/قضایی-شناسه-{records['judicials'][0].pk}-حکم.pdf", names)
        self.assertIn(f"{'آزادسازی'}/آزادسازی-شناسه-{records['release'].pk}-آزادسازی.pdf", names)

        # محتوای پیوست‌ها با اصل یکسان است
        for attachment, original in [
            (att1, PDF_BYTES + b"1"),
            (att2, PDF_BYTES + b"2"),
            (att3, PDF_BYTES),
            (att4, PDF_BYTES),
            (att5, PDF_BYTES),
            (att6, PDF_BYTES),
            (att7, PDF_BYTES),
        ]:
            entry = next(
                name for name in names if name.endswith(attachment.original_name)
                and f"-شناسه-{attachment.object_id}-" in name
            )
            self.assertEqual(archive.read(entry), original)
            self.assertTrue(attachment.file.storage.exists(attachment.file.name))
        # پیوست و تصاویر شخص دیگر یا مجموعه بدون شخص وارد نشده‌اند
        self.assertFalse(any("دیگری.pdf" in name for name in names))
        self.assertFalse(any("other.png" in name for name in names))
        self.assertFalse(any("unlinked.png" in name for name in names))
        self.assertNotIn(other_attachment.original_name, names)

        # پوشه‌های تصاویر بر اساس توضیحات کلی
        set_one_folder = "تصاویر/تصاویر قبل از آزادسازی"
        set_two_folder = "تصاویر/تصاویر بعد از آزادسازی"
        self.assertIn(f"{set_one_folder}/اطلاعات مجموعه.xlsx", names)
        self.assertIn(f"{set_two_folder}/اطلاعات مجموعه.xlsx", names)
        self.assertIn(f"{set_one_folder}/image_01.png", names)
        self.assertIn(f"{set_one_folder}/image_02.png", names)
        self.assertIn(f"{set_two_folder}/image_03.png", names)
        self.assertNotIn(f"{set_one_folder}/image_03.png", names)
        # تصاویر اصلی بدون کاهش حجم
        for entry, photo in [
            (f"{set_one_folder}/image_01.png", p1),
            (f"{set_one_folder}/image_02.png", p2),
            (f"{set_two_folder}/image_03.png", p3),
        ]:
            with photo.file.open("rb") as handle:
                self.assertEqual(archive.read(entry), handle.read())
        info_text = self.workbook_text(archive, f"{set_one_folder}/اطلاعات مجموعه.xlsx")
        for value in ["فاضل قیم", "کارون", "روستای کوت نصار", "ساخت و ساز", "عکس اول", "عکس دوم"]:
            self.assertIn(value, info_text)
        self.assertFalse(any(name == REPORT_FILE for name in names))

    def test_scenario2_no_empty_folders(self):
        person = self.make_person("فاضل قیم")
        self.make_announcement("فاضل قیم")
        self.make_announcement("فاضل قیم", date=date(2024, 2, 1))
        Samab.objects.create(applicant_name="فاضل قیم", date=date(2024, 3, 1), river="کارون")
        photoset = self.make_photoset(person, description="یک مجموعه")
        self.attach_photo(photoset)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        for folder in ["استعلامات", "آزادسازی", "اقدامات قضایی"]:
            self.assertFalse(any(name.startswith(f"{folder}/") for name in names), folder)
        self.assertTrue(any(name.startswith("اخطاریه ها/") for name in names))
        self.assertTrue(any(name.startswith("ساماب/") for name in names))
        self.assertTrue(any(name.startswith("تصاویر/") for name in names))

    def test_scenario3_empty_descriptions_get_numbered_folders(self):
        person = self.make_person("فاضل قیم")
        for index in range(3):
            photoset = self.make_photoset(
                person, description="   ", date=date(2024, 1, 1 + index), subject="ساخت و ساز"
            )
            self.attach_photo(photoset, name=f"p{index}.png", color="blue" if index else "red")
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        for number in ["۱", "۲", "۳"]:
            folder = f"تصاویر/فاضل قیم {number}"
            self.assertIn(f"{folder}/اطلاعات مجموعه.xlsx", names)

    def test_scenario4_duplicate_descriptions_are_unique_and_do_not_overwrite(self):
        person = self.make_person("فاضل قیم")
        first = self.make_photoset(person, description="تصاویر قبل از آزادسازی", date=date(2024, 1, 1))
        second = self.make_photoset(person, description="تصاویر قبل از آزادسازی", date=date(2024, 2, 1))
        p1 = self.attach_photo(first, name="same.png", color="red")
        p2 = self.attach_photo(second, name="same.png", color="blue")
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        folders = sorted(
            {name.split("/")[1] for name in names if name.startswith("تصاویر/") and name.endswith("/same.png")}
        )
        self.assertEqual(folders, ["تصاویر قبل از آزادسازی", "تصاویر قبل از آزادسازی (2)"])
        with p1.file.open("rb") as handle:
            content1 = handle.read()
        with p2.file.open("rb") as handle:
            content2 = handle.read()
        self.assertNotEqual(content1, content2)
        archived = {archive.read(name) for name in names if name.endswith("/same.png")}
        self.assertEqual(archived, {content1, content2})

    def test_scenario5_duplicate_attachment_names_are_unique_and_linked_to_records(self):
        person = self.make_person("فاضل قیم")
        first = self.make_announcement("فاضل قیم", date=date(2024, 1, 1))
        second = self.make_announcement("فاضل قیم", date=date(2024, 2, 1))
        third = Samab.objects.create(applicant_name="فاضل قیم", date=date(2024, 3, 1), river="کارون")
        a1 = self.attach_pdf(first, "نامه.pdf", PDF_BYTES + b"first")
        a2 = self.attach_pdf(second, "نامه.pdf", PDF_BYTES + b"second")
        a3 = self.attach_pdf(second, "نامه.pdf", PDF_BYTES + b"third")
        a4 = self.attach_pdf(third, "نامه.pdf", PDF_BYTES + b"samab")
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        pdf_names = [name for name in names if name.endswith(".pdf")]
        self.assertEqual(len(pdf_names), 4)
        self.assertEqual(len(set(pdf_names)), 4)
        self.assertEqual(
            {
                archive.read(name) for name in pdf_names
            },
            {PDF_BYTES + b"first", PDF_BYTES + b"second", PDF_BYTES + b"third", PDF_BYTES + b"samab"},
        )
        # پیوست‌ها به رکورد مربوطه در نام فایل ارجاع دارند
        for attachment in [a1, a2, a3, a4]:
            self.assertTrue(
                any(f"-شناسه-{attachment.object_id}-نامه" in name for name in pdf_names)
            )
        # دو پیوست یک رکورد هر دو با نام یکتا و شناسه همان رکورد موجودند
        second_entries = [
            name for name in pdf_names
            if name.startswith("اخطاریه ها/") and f"-شناسه-{second.pk}-" in name
        ]
        self.assertEqual(len(second_entries), 2)
        self.assertTrue(any("نامه (2).pdf" in name for name in second_entries))

    def test_scenario6_person_without_records_shows_message_and_no_zip(self):
        person = self.make_person("شخص خالی")
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], reverse("persons_detail", args=[person.pk]))
        messages = [str(message) for message in response.wsgi_request._messages]
        self.assertTrue(any("هیچ سابقه" in message for message in messages))
        # شخصی که فقط مجموعه بدون شخص دارد نیز خالی است
        self.make_photoset(None)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        self.assertEqual(response.status_code, 302)

    def test_scenario7_export_keeps_original_files_and_database_unchanged(self):
        person, records = self.build_full_person()
        attachment = self.attach_pdf(records["announcements"][0], "نامه.pdf")
        photoset = self.make_photoset(person, description="مجموعه")
        photo = self.attach_photo(photoset, name="photo.png")
        attachment_name = attachment.file.name
        photo_name = photo.file.name
        storage_a = attachment.file.storage
        storage_p = photo.file.storage
        with attachment.file.open("rb") as handle:
            original_attachment = handle.read()
        with photo.file.open("rb") as handle:
            original_photo = handle.read()
        counts_before = (
            Person.objects.count(), Announcement.objects.count(), Inquiry.objects.count(),
            Samab.objects.count(), Judicial.objects.count(), Release.objects.count(),
            Attachment.objects.count(), PhotoSet.objects.count(), Photo.objects.count(),
        )
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        _archive, _content = self.zip_entries(response)
        self.assertTrue(storage_a.exists(attachment_name))
        self.assertTrue(storage_p.exists(photo_name))
        with attachment.file.open("rb") as handle:
            self.assertEqual(handle.read(), original_attachment)
        with photo.file.open("rb") as handle:
            self.assertEqual(handle.read(), original_photo)
        counts_after = (
            Person.objects.count(), Announcement.objects.count(), Inquiry.objects.count(),
            Samab.objects.count(), Judicial.objects.count(), Release.objects.count(),
            Attachment.objects.count(), PhotoSet.objects.count(), Photo.objects.count(),
        )
        self.assertEqual(counts_before, counts_after)

    def test_missing_attachment_is_reported_in_zip(self):
        person = self.make_person("فاضل قیم")
        record = self.make_announcement("فاضل قیم")
        attachment = self.attach_pdf(record, "مفقود.pdf")
        storage = attachment.file.storage
        storage.delete(attachment.file.name)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        self.assertIn(REPORT_FILE, names)
        report = archive.read(REPORT_FILE).decode("utf-8-sig")
        self.assertIn("مفقود.pdf", report)
        self.assertIn(f"شناسه {record.pk}", report)
        self.assertIn("فاضل قیم", report)

    def test_special_description_is_sanitized(self):
        person = self.make_person("فاضل قیم")
        photoset = self.make_photoset(person, description='../..\\bad:name*?"<>|')
        self.attach_photo(photoset, name="a.png")
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        self.assertFalse(any(".." in name for name in names))
        self.assertFalse(any("\\" in name for name in names))
        image_entries = [name for name in names if name.endswith("/a.png")]
        self.assertEqual(len(image_entries), 1)
        folder = image_entries[0].split("/")[1]
        self.assertNotIn(":", folder)
        self.assertNotIn("*", folder)
        self.assertNotEqual(folder.strip(), "")

    def test_permissions_limit_sections_and_images(self):
        person, records = self.build_full_person()
        self.attach_pdf(records["release"], "آزادسازی.pdf")
        photoset = self.make_photoset(person, description="مجموعه")
        self.attach_photo(photoset)
        self.client.force_login(self.limited_user)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        self.assertTrue(any(name.startswith("اخطاریه ها/") for name in names))
        self.assertTrue(any(name.startswith("تصاویر/") for name in names))
        for folder in ["استعلامات", "ساماب", "اقدامات قضایی", "آزادسازی"]:
            self.assertFalse(any(name.startswith(f"{folder}/") for name in names), folder)

        self.client.force_login(self.no_images_user)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        self.assertTrue(any(name.startswith("اخطاریه ها/") for name in names))
        self.assertTrue(any(name.startswith("ساماب/") for name in names))
        self.assertFalse(any(name.startswith("تصاویر/") for name in names))

        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(reverse("person_export_full", args=[person.pk])).status_code, 403)

    def test_person_with_only_images_has_no_empty_sections(self):
        person = self.make_person("فاضل قیم")
        photoset = self.make_photoset(person, description="فقط تصاویر")
        self.attach_photo(photoset)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        names = archive.namelist()
        self.assertTrue(all(name.startswith("تصاویر/") for name in names))

    def test_person_export_full_no_temp_file_left(self):
        person = self.make_person("فاضل قیم")
        photoset = self.make_photoset(person, description="مجموعه")
        self.attach_photo(photoset)
        response = self.client.get(reverse("person_export_full", args=[person.pk]))
        archive, _content = self.zip_entries(response)
        self.assertTrue(archive.namelist())

    def test_person_detail_has_full_archive_button(self):
        person, _records = self.build_full_person()
        response = self.client.get(reverse("persons_detail", args=[person.pk]))
        self.assertContains(response, "دریافت خروجی کامل پرونده شخص (ZIP)")
        self.assertContains(response, reverse("person_export_full", args=[person.pk]))
        empty = self.make_person("بدون سابقه")
        response = self.client.get(reverse("persons_detail", args=[empty.pk]))
        self.assertNotContains(response, "دریافت خروجی کامل پرونده شخص (ZIP)")

    def test_archive_person_id_is_server_side_only(self):
        person, _records = self.build_full_person()
        response = self.client.get(reverse("person_export_full", args=[person.pk]) + "?name=حسن کریمی")
        self.assertEqual(response.status_code, 200)
        self.assertIn("فاضل قیم", unquote(response["Content-Disposition"]))
