"""تست‌های قابلیت بارگذاری PDF و تکمیل خودکار فرم ساماب."""
import hashlib
import shutil
import tempfile
from decimal import Decimal

import fitz
from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.core.jalali import parse_jalali

from .models import Attachment, Samab
from .pdf_import import PdfImportError
from .samab_pdf_import import (
    _parse_area,
    extract_samab_data,
    samab_form_values,
)

SAMPLE_PATH = settings.BASE_DIR / "نمونه ساماب.pdf"
TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-samab-pdf-media-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)


def sample_bytes() -> bytes:
    return SAMPLE_PATH.read_bytes()


def sample_file(name: str = "نمونه ساماب.pdf"):
    return SimpleUploadedFile(name, sample_bytes(), content_type="application/pdf")


def plain_pdf(text: str = "Samab report without the expected table") -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), text, fontsize=12)
    data = document.tobytes()
    document.close()
    return data


def encrypted_pdf() -> bytes:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "secret samab report", fontsize=12)
    data = document.tobytes(
        encryption=fitz.PDF_ENCRYPT_AES_256,
        user_pw="user-secret",
        owner_pw="owner-secret",
        permissions=0,
    )
    document.close()
    return data


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class SamabPdfExtractionTests(TestCase):
    """استخراج مستقیم اطلاعات از فایل واقعی نمونه ساماب."""

    def test_reference_file_is_a_real_pdf(self):
        data = sample_bytes()
        self.assertTrue(SAMPLE_PATH.is_file())
        self.assertTrue(data.startswith(b"%PDF"))

    def test_extracts_date_and_opinion_number(self):
        data = extract_samab_data(sample_bytes())
        # تاریخ چاپ‌شده در سربرگ فایل واقعی
        self.assertEqual(data["date"], "1405/09/24")
        self.assertEqual(data["opinion_no"], "5/10540")

    def test_extracts_applicant_and_subscription_number(self):
        data = extract_samab_data(sample_bytes())
        self.assertEqual(data["applicant_name"], "فاضل قیم")
        self.assertEqual(data["subscription_no"], "231476")
        self.assertEqual(data["river"], "بهمنشیر")

    def test_extracts_all_five_area_values(self):
        data = extract_samab_data(sample_bytes())
        self.assertEqual(data["total_area"], "0.53")
        self.assertEqual(data["flood_plain_area"], "0")
        self.assertEqual(data["quantitative_buffer_area"], "0")
        self.assertEqual(data["qualitative_buffer_area"], "0")
        self.assertEqual(data["outside_buffer_area"], "0.53")

    def test_zero_values_are_detected_not_empty(self):
        data = extract_samab_data(sample_bytes())
        for field in ("flood_plain_area", "quantitative_buffer_area", "qualitative_buffer_area"):
            self.assertEqual(data[field], "0")
            self.assertNotEqual(data[field], "")

    def test_samab_data_keeps_registration_and_archive_empty(self):
        values = samab_form_values(extract_samab_data(sample_bytes()))
        self.assertNotIn("registered_by", values)
        self.assertNotIn("archive_no", values)
        self.assertNotIn("region", values)

    def test_area_parser_distinguishes_zero_decimal_and_empty(self):
        self.assertEqual(_parse_area("0"), "0")
        self.assertEqual(_parse_area("0.53"), "0.53")
        self.assertEqual(_parse_area("۰٫۵۳"), "0.53")
        self.assertEqual(_parse_area("۱۲"), "12")
        self.assertIsNone(_parse_area(""))
        self.assertIsNone(_parse_area("بدون مقدار"))
        self.assertIsNone(_parse_area("-1"))

    def test_pdf_without_samab_table_is_rejected(self):
        with self.assertRaises(PdfImportError):
            extract_samab_data(plain_pdf())

    def test_corrupt_pdf_is_rejected(self):
        with self.assertRaises(PdfImportError):
            extract_samab_data(b"%PDF-1.4 broken content")

    def test_non_pdf_content_is_rejected(self):
        with self.assertRaises(PdfImportError):
            extract_samab_data(b"GIF89a not a pdf")

    def test_encrypted_pdf_is_rejected(self):
        with self.assertRaises(PdfImportError) as ctx:
            extract_samab_data(encrypted_pdf())
        self.assertIn("رمز", str(ctx.exception))


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT)
class SamabPdfEndpointTests(TestCase):
    """مسیر استخراج PDF ساماب: دسترسی، اعتبارسنجی فایل و نبود رکورد."""

    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="manager", password="ManagerPass123", role=User.Role.MANAGER
        )
        cls.user = User.objects.create_user(
            username="expert",
            password="ExpertPass123",
            role=User.Role.USER,
            allowed_sections=["samab"],
            can_edit=True,
        )
        cls.readonly = User.objects.create_user(
            username="viewer",
            password="ViewerPass123",
            role=User.Role.USER,
            allowed_sections=["samab"],
            can_edit=False,
        )
        cls.no_access = User.objects.create_user(
            username="other",
            password="OtherPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
            can_edit=True,
        )

    def post_pdf(self, file):
        return self.client.post(reverse("samab_pdf_extract"), {"pdf": file})

    def test_anonymous_cannot_use_feature(self):
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 403)

    def test_user_without_samab_access_is_denied(self):
        self.client.force_login(self.no_access)
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 403)

    def test_readonly_user_is_denied(self):
        self.client.force_login(self.readonly)
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 403)

    def test_get_is_not_allowed(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("samab_pdf_extract")).status_code, 405)

    def test_success_returns_all_form_values_and_creates_no_record(self):
        self.client.force_login(self.user)
        response = self.post_pdf(sample_file())
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        data = payload["data"]
        self.assertEqual(data["applicant_name"], "فاضل قیم")
        self.assertEqual(data["date"], "1405/09/24")
        self.assertEqual(data["river"], "بهمنشیر")
        self.assertEqual(data["subscription_no"], "231476")
        self.assertEqual(data["opinion_no"], "5/10540")
        self.assertEqual(data["total_area"], "0.53")
        self.assertEqual(data["flood_plain_area"], "0")
        self.assertEqual(data["quantitative_buffer_area"], "0")
        self.assertEqual(data["qualitative_buffer_area"], "0")
        self.assertEqual(data["outside_buffer_area"], "0.53")
        self.assertNotIn("registered_by", data)
        self.assertNotIn("archive_no", data)
        self.assertEqual(Samab.objects.count(), 0)

    def test_repeated_upload_creates_no_record_or_attachment(self):
        self.client.force_login(self.user)
        self.post_pdf(sample_file())
        self.post_pdf(sample_file())
        self.assertEqual(Samab.objects.count(), 0)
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
        file = SimpleUploadedFile("plain.pdf", plain_pdf(), content_type="application/pdf")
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
class SamabSaveTests(TestCase):
    """ثبت نهایی رکورد از فرم موجود و پیوست شدن فایل PDF."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(
            username="expert",
            password="ExpertPass123",
            role=User.Role.USER,
            allowed_sections=["samab", "visit"],
            can_edit=True,
        )

    def payload(self, **overrides):
        data = {
            "applicant_name": "فاضل قیم",
            "date": "1405/09/24",
            "river": "بهمنشیر",
            "region": "",
            "subscription_no": "231476",
            "opinion_no": "5/10540",
            "total_area": "0.53",
            "flood_plain_area": "0",
            "quantitative_buffer_area": "0",
            "qualitative_buffer_area": "0",
            "outside_buffer_area": "0.53",
            "registered_by": "",
            "archive_no": "",
        }
        data.update(overrides)
        return data

    def test_form_attaches_pdf_to_the_single_record_and_keeps_bytes(self):
        self.client.force_login(self.user)
        original = sample_bytes()
        response = self.client.post(
            reverse("record_create", args=["samab"]), {**self.payload(), "files": [sample_file()]}
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Samab.objects.count(), 1)
        record = Samab.objects.get()
        self.assertEqual(record.applicant_name, "فاضل قیم")
        self.assertEqual(record.date, parse_jalali("1405/09/24"))
        self.assertEqual(record.river, "بهمنشیر")
        self.assertEqual(record.subscription_no, 231476)
        self.assertEqual(record.opinion_no, "5/10540")
        self.assertEqual(record.total_area, Decimal("0.53"))
        self.assertEqual(record.flood_plain_area, Decimal("0"))
        self.assertEqual(record.quantitative_buffer_area, Decimal("0"))
        self.assertEqual(record.qualitative_buffer_area, Decimal("0"))
        self.assertEqual(record.outside_buffer_area, Decimal("0.53"))
        self.assertEqual(record.registered_by, "")
        self.assertEqual(record.archive_no, "")
        attachments = Attachment.objects.filter(object_id=record.pk)
        self.assertEqual(attachments.count(), 1)
        attachment = attachments.first()
        self.assertEqual(attachment.content_object, record)
        self.assertEqual(attachment.original_name, "نمونه ساماب.pdf")
        with attachment.file.open("rb") as handle:
            stored = handle.read()
        self.assertEqual(len(stored), len(original))
        self.assertEqual(hashlib.sha256(stored).hexdigest(), hashlib.sha256(original).hexdigest())

    def test_user_can_edit_extracted_values_before_saving(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["samab"]),
            self.payload(applicant_name="متقاضی اصلاح‌شده", total_area="1.25"),
        )
        self.assertEqual(response.status_code, 302)
        record = Samab.objects.get()
        self.assertEqual(record.applicant_name, "متقاضی اصلاح‌شده")
        self.assertEqual(record.total_area, Decimal("1.25"))

    def test_record_page_shows_samab_drop_zone_before_fields(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse("record_create", args=["samab"])).content.decode()
        page = self.client.get(reverse("record_create", args=["samab"]))
        self.assertContains(page, "data-samab-pdf-zone")
        self.assertContains(page, "js/samab_pdf.js")
        self.assertContains(page, "تکمیل خودکار از گزارش PDF")
        zone_index = html.find("data-samab-pdf-zone")
        info_index = html.find("اطلاعات ساماب")
        self.assertGreaterEqual(zone_index, 0)
        self.assertGreaterEqual(info_index, 0)
        self.assertLess(zone_index, info_index)

    def test_visit_form_does_not_show_samab_drop_zone(self):
        self.client.force_login(self.user)
        page = self.client.get(reverse("record_create", args=["visit"]))
        self.assertNotContains(page, "data-samab-pdf-zone")
        self.assertNotContains(page, "js/samab_pdf.js")
