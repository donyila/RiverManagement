"""تست‌های جستجو، گزارش اکسل، داشبورد، پشتیبان‌گیری و بازیابی."""
import io
import shutil
import tempfile
import zipfile
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.models import User
from apps.records.models import Announcement, Attachment, Judicial, Release, Visit

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-test-media-")
TEST_BACKUP_ROOT = tempfile.mkdtemp(prefix="river-test-backups-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)
    shutil.rmtree(TEST_BACKUP_ROOT, ignore_errors=True)


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, BACKUP_ROOT=TEST_BACKUP_ROOT)
class CoreTestBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="boss", password="BossPass123", role=User.Role.MANAGER, full_name="مدیر سامانه"
        )
        cls.records = []
        cls.records.append(
            Announcement.objects.create(
                violator_name="متخلف الف",
                date=date(2024, 5, 1),
                river="کارون",
                region="روستای یک",
                utm_x=1,
                utm_y=2,
                violation_type="ساخت و ساز",
                archive_no="A-1",
                created_by=cls.manager,
            )
        )
        cls.records.append(
            Announcement.objects.create(
                violator_name="متخلف ب",
                date=date(2023, 6, 1),
                river="اروند",
                region="روستای دو",
                utm_x=1,
                utm_y=2,
                violation_type="کشت در بستر سیلابی",
                archive_no="A-2",
                created_by=cls.manager,
            )
        )
        cls.records.append(
            Visit.objects.create(
                visit_location="پل کارون",
                date=date(2024, 6, 10),
                river="کارون",
                inspector_name="کارشناس الف",
                created_by=cls.manager,
            )
        )
        cls.records.append(
            Release.objects.create(
                violator_name="متخلف ج",
                date=date(2024, 7, 1),
                river="کارون",
                region="روستای یک",
                violation_type="تسطیح اراضی بستر",
                released_area=12.5,
                registered_by="کارشناس آزادسازی",
                created_by=cls.manager,
            )
        )
        cls.records.append(
            Judicial.objects.create(
                violator_name="متخلف د",
                date=date(2024, 8, 1),
                river="بهمنشیر",
                region="روستای سه",
                violation_type="ساخت و ساز",
                last_status="منتهی به رفع تصرف",
                created_by=cls.manager,
            )
        )


class SearchTests(CoreTestBase):
    def setUp(self):
        self.client.force_login(self.manager)

    def test_search_across_all_sections(self):
        response = self.client.get(reverse("search"), {"q": "متخلف"})
        self.assertEqual(response.status_code, 200)
        record_sections = {
            item["section"]["key"] for item in response.context["results"] if item.get("kind") == "record"
        }
        self.assertEqual(record_sections, {"announcement", "release", "judicial"})
        person_results = [item for item in response.context["results"] if item.get("kind") == "person"]
        self.assertEqual(response.context["counts"]["announcement"], 2)
        self.assertEqual(response.context["counts"]["release"], 1)
        self.assertEqual(response.context["counts"]["judicial"], 1)
        self.assertEqual(len(person_results), 4)
        self.assertEqual(len(response.context["results"]), 8)

    def test_combined_filters_year_and_river(self):
        response = self.client.get(reverse("search"), {"section": "all", "river": "کارون", "year": "1403"})
        results = response.context["results"]
        self.assertEqual(len(results), 3)  # اخطاریه، بازدید و آزادسازی سال ۱۴۰۳ در کارون
        self.assertTrue(all(item["object"].river == "کارون" for item in results))

        response = self.client.get(reverse("search"), {"section": "announcement", "year": "1402"})
        results = response.context["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["object"].violator_name, "متخلف ب")

    def test_specific_filter_limits_sections(self):
        response = self.client.get(reverse("search"), {"last_status": "رفع تصرف"})
        results = response.context["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["section"]["key"], "judicial")

    def test_partial_name_and_arabic_letters(self):
        Announcement.objects.create(
            violator_name="حسين كاظمي",
            date=date(2024, 9, 1),
            river="کارون",
            utm_x=1,
            utm_y=2,
            violation_type="ساخت و ساز",
        )
        response = self.client.get(reverse("search"), {"q": "حسین کاظمی"})
        records = [item for item in response.context["results"] if item.get("kind") == "record"]
        persons = [item for item in response.context["results"] if item.get("kind") == "person"]
        self.assertEqual(len(records), 1)
        self.assertEqual(len(persons), 1)
        self.assertEqual(persons[0]["object"].full_name, "حسین کاظمی")

    def test_date_range_filter(self):
        response = self.client.get(
            reverse("search"), {"date_from": "1403/01/01", "date_to": "1403/12/29"}
        )
        self.assertEqual(len(response.context["results"]), 4)


class ExcelExportTests(CoreTestBase):
    def setUp(self):
        self.client.force_login(self.manager)

    def test_section_export_workbook_structure(self):
        response = self.client.get(reverse("record_export", args=["announcement"]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("spreadsheetml", response["Content-Type"])
        workbook = load_workbook(io.BytesIO(response.content))
        sheet = workbook.active
        self.assertTrue(sheet.sheet_view.rightToLeft)
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertIsNotNone(sheet.auto_filter.ref)
        headers = [cell.value for cell in sheet[1]]
        self.assertEqual(headers[1], "نام متخلف")
        self.assertEqual(headers[2], "تاریخ")
        self.assertIn("کارون", [cell.value for cell in sheet[2]])
        self.assertEqual(sheet.max_row, 3)
        dates = [sheet.cell(row=row, column=3).value for row in range(2, sheet.max_row + 1)]
        self.assertTrue(all(value.count("/") == 2 for value in dates))

    def test_filtered_export_matches_filters(self):
        response = self.client.get(reverse("record_export", args=["announcement"]), {"river": "اروند"})
        workbook = load_workbook(io.BytesIO(response.content))
        sheet = workbook.active
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet.cell(row=2, column=4).value, "اروند")

    def test_full_report_export_has_summary_and_sections(self):
        response = self.client.get(reverse("report_export"), {"section": "all"})
        workbook = load_workbook(io.BytesIO(response.content))
        titles = workbook.sheetnames
        self.assertIn("خلاصه گزارش", titles)
        self.assertIn("اخطاریه‌ها", titles)
        self.assertIn("آزادسازی", titles)

    def test_report_page_counts(self):
        response = self.client.get(reverse("reports"), {"river": "کارون"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total"], 3)


class DashboardTests(CoreTestBase):
    def setUp(self):
        self.client.force_login(self.manager)

    def test_dashboard_counts_and_area(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["total_records"], 5)
        self.assertEqual(float(response.context["released_area"]), 12.5)
        cards = {card["key"]: card["count"] for card in response.context["cards"]}
        self.assertEqual(cards["announcement"], 2)
        self.assertEqual(cards["release"], 1)

    def test_dashboard_year_filter(self):
        response = self.client.get(reverse("dashboard"), {"year": "1402"})
        self.assertEqual(response.context["total_records"], 1)

    def test_stats_page(self):
        response = self.client.get(reverse("stats"))
        self.assertEqual(response.status_code, 200)
        rivers = {row["river"]: row["total"] for row in response.context["by_river"]}
        self.assertEqual(rivers["کارون"], 3)


class BackupTests(CoreTestBase):
    def setUp(self):
        self.client.force_login(self.manager)

    def test_backup_contains_database_and_media_then_restore(self):
        attachment = Attachment.objects.create(
            content_type=__import__("django.contrib.contenttypes.models", fromlist=["ContentType"]).ContentType.objects.get_for_model(Announcement),
            object_id=self.records[0].pk,
            original_name="doc.pdf",
            size=len(PDF_BYTES),
            file=SimpleUploadedFile("doc.pdf", PDF_BYTES, content_type="application/pdf"),
        )
        response = self.client.post(reverse("backup_create"), {"note": "تست"})
        self.assertEqual(response.status_code, 302)

        from apps.core import backup as backup_service

        backups = backup_service.list_backups()
        self.assertTrue(backups)
        backup_path = backup_service.safe_backup_path(backups[0]["name"])
        with zipfile.ZipFile(backup_path) as archive:
            names = archive.namelist()
        self.assertIn("database.json", names)
        self.assertIn("manifest.json", names)
        self.assertTrue(any(name.startswith("media/attachments/") for name in names))

        deleted_name = self.records[0].violator_name
        Announcement.objects.all().delete()
        self.assertEqual(Announcement.objects.count(), 0)

        with open(backup_path, "rb") as handle:
            upload = SimpleUploadedFile("restore.zip", handle.read(), content_type="application/zip")
        response = self.client.post(reverse("backup_restore"), {"backup_file": upload})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Announcement.objects.count(), 2)
        self.assertTrue(Announcement.objects.filter(violator_name=deleted_name).exists())
        self.assertEqual(Attachment.objects.count(), 1)
        attachment.refresh_from_db()
        self.assertTrue(attachment.file.storage.exists(attachment.file.name))

    def test_backup_list_page_for_manager_only(self):
        normal = User.objects.create_user(username="n1", password="NormalPass123", role=User.Role.USER)
        self.client.force_login(normal)
        response = self.client.get(reverse("backup_list"))
        self.assertIn(response.status_code, (302, 403))

        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("backup_list")).status_code, 200)


class AuditTests(CoreTestBase):
    def test_audit_log_records_create(self):
        from apps.core.models import AuditLog

        self.client.force_login(self.manager)
        self.client.post(
            reverse("record_create", args=["visit"]),
            {
                "visit_location": "بازدید جدید",
                "date": "1403/07/01",
                "river": "کارون",
                "inspector_name": "کارشناس",
                "driver_name": "راننده",
                "archive_no": "V-9",
            },
        )
        log = AuditLog.objects.filter(action=AuditLog.Action.CREATE, section="visit").first()
        self.assertIsNotNone(log)
        self.assertEqual(log.user, self.manager)
