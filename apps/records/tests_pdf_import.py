"""تست‌های قابلیت بارگذاری PDF و تکمیل خودکار فرم بازدید."""
import shutil
import tempfile

import fitz
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User

from .models import Attachment, Visit
from .pdf_import import PdfImportError, extract_visit_data

SAMPLE_PATH = settings.BASE_DIR / "apps/records" / "tests_data" / "visit_report_sample.pdf"
TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-pdf-media-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)


def sample_bytes() -> bytes:
    return SAMPLE_PATH.read_bytes()


def sample_file(name: str = "گزارش-بازدید.pdf"):
    return SimpleUploadedFile(name, sample_bytes(), content_type="application/pdf")


def latin_pdf(text: str = "Visit report without the expected table") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = document.tobytes()
    document.close()
    return data


def encrypted_pdf() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "secret visit report", fontsize=12)
    data = document.tobytes(
        encryption=fitz.PDF_ENCRYPT_AES_256,
        user_pw="user-secret",
        owner_pw="owner-secret",
        permissions=0,
    )
    document.close()
    return data


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class PdfExtractionTests(TestCase):
    """استخراج مستقیم اطلاعات از فایل نمونه."""

    def test_extracts_all_five_columns(self):
        data = extract_visit_data(sample_bytes())
        self.assertEqual(data["date"], "1405/09/20")
        self.assertEqual(data["river"], "کارون")
        self.assertEqual(data["driver"], "اسحاق چاملی")

    def test_extracts_persian_text_without_corruption(self):
        data = extract_visit_data(sample_bytes())
        self.assertIn("قصبه منیعات", data["place"])
        self.assertIn("علی دنیایی زاده", data["inspector"])
        self.assertIn("کارون", data["river"])

    def test_extracts_all_locations_of_one_cell(self):
        data = extract_visit_data(sample_bytes())
        self.assertEqual(data["place"], ["قصبه منیعات", "زویدات", "مشریجه"])

    def test_extracts_all_inspectors_of_one_cell(self):
        data = extract_visit_data(sample_bytes())
        self.assertEqual(data["inspector"], ["علی دنیایی زاده", "حمید فرهانی عرب"])

    def test_preserves_rtl_reading_order(self):
        data = extract_visit_data(sample_bytes())
        self.assertEqual(data["place"][0], "قصبه منیعات")
        self.assertEqual(data["place"][-1], "مشریجه")
        self.assertEqual(data["inspector"][0], "علی دنیایی زاده")
        self.assertEqual(data["inspector"][-1], "حمید فرهانی عرب")

    def test_jalali_date_format(self):
        data = extract_visit_data(sample_bytes())
        self.assertRegex(data["date"], r"^\d{4}/\d{2}/\d{2}$")
        self.assertTrue(data["date"].startswith("1405"))

    def test_pdf_without_headers_is_rejected(self):
        with self.assertRaises(PdfImportError):
            extract_visit_data(latin_pdf())

    def test_corrupt_pdf_is_rejected(self):
        with self.assertRaises(PdfImportError):
            extract_visit_data(b"%PDF-1.4 broken content")

    def test_non_pdf_content_is_rejected(self):
        with self.assertRaises(PdfImportError):
            extract_visit_data(b"GIF89a not a pdf")

    def test_encrypted_pdf_is_rejected(self):
        with self.assertRaises(PdfImportError) as ctx:
            extract_visit_data(encrypted_pdf())
        self.assertIn("رمز", str(ctx.exception))


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class VisitPdfEndpointTests(TestCase):
    """مسیر استخراج PDF: دسترسی، اعتبارسنجی فایل و نبود رکورد."""

    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="manager", password="ManagerPass123", role=User.Role.MANAGER
        )
        cls.user = User.objects.create_user(
            username="expert",
            password="ExpertPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
            can_edit=True,
        )
        cls.readonly = User.objects.create_user(
            username="viewer", password="ViewerPass123", role=User.Role.USER,
            allowed_sections=["visit"], can_edit=False,
        )
        cls.no_access = User.objects.create_user(
            username="other", password="OtherPass123", role=User.Role.USER, allowed_sections=[],
        )

    def post_pdf(self, file):
        return self.client.post(reverse("visit_pdf_extract"), {"pdf": file})

    def test_anonymous_cannot_use_feature(self):
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 403)

    def test_user_without_visit_access_is_denied(self):
        self.client.force_login(self.no_access)
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 403)

    def test_readonly_user_is_denied(self):
        self.client.force_login(self.readonly)
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 403)

    def test_get_is_not_allowed(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("visit_pdf_extract")).status_code, 405)

    def test_success_returns_form_values_and_creates_no_record(self):
        self.client.force_login(self.user)
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        data = payload["data"]
        self.assertEqual(data["visit_location"], "قصبه منیعات، زویدات، مشریجه")
        self.assertEqual(data["date"], "1405/09/20")
        self.assertEqual(data["river"], "کارون")
        self.assertEqual(data["inspector_name"], "علی دنیایی زاده، حمید فرهانی عرب")
        self.assertEqual(data["driver_name"], "اسحاق چاملی")
        self.assertEqual(Visit.objects.count(), 0)

    def test_repeated_upload_creates_no_record(self):
        self.client.force_login(self.user)
        self.post_pdf(sample_file())
        self.post_pdf(sample_file())
        self.assertEqual(Visit.objects.count(), 0)
        self.assertEqual(Attachment.objects.count(), 0)

    def test_non_pdf_file_is_rejected(self):
        self.client.force_login(self.user)
        file = SimpleUploadedFile("report.docx", sample_bytes(), content_type="application/msword")
        response = self.post_pdf(file)
        self.assertEqual(response.status_code, 400)
        self.assertIn("PDF", response.json()["error"])

    def test_file_size_limit_is_enforced(self):
        self.client.force_login(self.user)
        with self.settings(MAX_ATTACHMENT_SIZE=64):
            response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 400)
        self.assertIn("حد مجاز", response.json()["error"])

    def test_corrupt_pdf_returns_persian_error(self):
        self.client.force_login(self.user)
        file = SimpleUploadedFile("broken.pdf", b"%PDF-1.4 broken", content_type="application/pdf")
        response = self.post_pdf(file)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(response.json()["error"])

    def test_pdf_without_table_returns_persian_error(self):
        self.client.force_login(self.user)
        file = SimpleUploadedFile("plain.pdf", latin_pdf(), content_type="application/pdf")
        response = self.post_pdf(file)
        self.assertEqual(response.status_code, 400)
        self.assertIn("شناسایی", response.json()["error"])

    def test_encrypted_pdf_returns_persian_error(self):
        self.client.force_login(self.user)
        file = SimpleUploadedFile("locked.pdf", encrypted_pdf(), content_type="application/pdf")
        response = self.post_pdf(file)
        self.assertEqual(response.status_code, 400)
        self.assertIn("رمز", response.json()["error"])


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class VisitSaveTests(TestCase):
    """ثبت نهایی رکورد از فرم موجود و پیوست شدن فایل PDF."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="expert",
            password="ExpertPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
            can_edit=True,
        )

    def payload(self, **overrides):
        data = {
            "visit_location": "قصبه منیعات، زویدات، مشریجه",
            "date": "1405/09/20",
            "river": "کارون",
            "inspector_name": "علی دنیایی زاده، حمید فرهانی عرب",
            "driver_name": "اسحاق چاملی",
            "archive_no": "",
        }
        data.update(overrides)
        return data

    def test_form_attaches_pdf_to_the_single_record(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["visit"]), {**self.payload(), "files": [sample_file()]}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Visit.objects.count(), 1)
        record = Visit.objects.get()
        self.assertEqual(record.visit_location, "قصبه منیعات، زویدات، مشریجه")
        self.assertEqual(record.inspector_name, "علی دنیایی زاده، حمید فرهانی عرب")
        attachments = Attachment.objects.filter(object_id=record.pk)
        self.assertEqual(attachments.count(), 1)
        self.assertEqual(attachments.first().content_object, record)

    def test_manual_form_still_works(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["visit"]),
            self.payload(visit_location="محل دستی", driver_name="راننده دستی"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Visit.objects.count(), 1)
        self.assertEqual(Visit.objects.get().visit_location, "محل دستی")

    def test_previous_records_are_kept(self):
        self.client.force_login(self.user)
        Visit.objects.create(visit_location="سابقه قبلی", date="2024-01-01", river="کارون")
        self.client.post(reverse("record_create", args=["visit"]), self.payload())
        self.assertEqual(Visit.objects.count(), 2)
        self.assertTrue(Visit.objects.filter(visit_location="سابقه قبلی").exists())

    def test_form_page_shows_drop_zone_only_for_visit(self):
        self.client.force_login(self.user)
        visit_page = self.client.get(reverse("record_create", args=["visit"]))
        self.assertContains(visit_page, "data-visit-pdf-zone")
        self.assertContains(visit_page, "js/visit_pdf.js")
