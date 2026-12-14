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
from .pdf_import import (
    PdfImportError,
    _cell_items,
    _cell_text,
    _column_ranges,
    _find_headers,
    _parse_date,
    extract_visit_data,
)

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

    def test_pdf_section_comes_before_visit_fields(self):
        """مرحله اول فرم، بارگذاری PDF است و اطلاعات بازدید بعد از آن می‌آید."""
        self.client.force_login(self.user)
        html = self.client.get(reverse("record_create", args=["visit"])).content.decode()
        pdf_index = html.find("data-visit-pdf-zone")
        info_index = html.find("اطلاعات بازدید")
        self.assertGreaterEqual(pdf_index, 0)
        self.assertGreaterEqual(info_index, 0)
        self.assertLess(pdf_index, info_index)


def _word(text, x0, y0, x1, y1, index):
    return {"text": text, "bbox": (x0, y0, x1, y1), "index": index}


class GluedTableTests(TestCase):
    """جدولی که در استخراج متن، عنوان‌ها و سلول‌هایش به هم چسبیده‌اند."""

    HEADERS = [
        ("محل بازدید", 417.0, 595.0),
        ("تاریخ", 339.0, 417.0),
        ("رودخانه", 263.0, 339.0),
        ("کارشناس بازدید کننده", 142.0, 263.0),
        ("راننده", 0.0, 142.0),
    ]

    def header_words(self):
        return [
            _word(text, left + 5, 140.0, right - 5, 156.0, index)
            for index, (text, left, right) in enumerate(self.HEADERS)
        ]

    def ranges(self):
        return _column_ranges(_find_headers(self.header_words()), 595.0)

    def test_all_five_titles_found_when_glued_in_one_word(self):
        glued = "محل بازدیدتاریخرودخانهکارشناس بازدیدکنندهراننده"
        headers = _find_headers([_word(glued, 40.0, 140.0, 570.0, 156.0, 0)])
        self.assertIsNotNone(headers, "عنوان‌های چسبیده باید شناسایی شوند")
        self.assertEqual([field for field, _bbox in headers], ["place", "date", "river", "inspector", "driver"])
        centers = {field: (bbox[0] + bbox[2]) / 2 for field, bbox in headers}
        self.assertGreater(centers["place"], centers["driver"])
        self.assertGreater(centers["date"], centers["river"])

    def test_glued_date_and_river_are_split_between_columns(self):
        ranges = self.ranges()
        row = [_word("1405/09/20کارون", 263.0, 168.0, 417.0, 184.0, 0)]
        self.assertIn("کارون", _cell_items([row], "river", ranges))
        self.assertEqual(_parse_date(_cell_text([row], "date", ranges)), "1405/09/20")


def _chars(text, left, right, y0, y1, start_index=0):
    """نویسه‌های یک ردیف به ترتیب چیدمان راست‌به‌چپ."""
    chars = [char for char in text if not char.isspace()]
    step = (right - left) / max(len(chars), 1)
    result = []
    for position, char in enumerate(chars):
        x1 = right - step * position
        result.append(
            {"char": char, "bbox": (x1 - step, y0, x1, y1), "index": start_index + position}
        )
    return result


class RawCharHeaderTests(TestCase):
    """تشخیص عنوان‌ها از روی نویسه‌های واقعی صفحه، وقتی تقسیم کلمه‌ها معیوب است."""

    def test_headers_found_from_chars_without_usable_words(self):
        chars = _chars("محل بازدید تاریخ رودخانه کارشناس بازدیدکننده راننده", 40.0, 570.0, 140.0, 156.0)
        headers = _find_headers([], chars)
        self.assertIsNotNone(headers, "عنوان‌ها باید از نویسه‌ها شناسایی شوند")
        self.assertEqual(
            [field for field, _bbox in headers], ["place", "date", "river", "inspector", "driver"]
        )
        centers = {field: (bbox[0] + bbox[2]) / 2 for field, bbox in headers}
        self.assertGreater(centers["place"], centers["date"])
        self.assertGreater(centers["date"], centers["river"])
        self.assertGreater(centers["river"], centers["inspector"])
        self.assertGreater(centers["inspector"], centers["driver"])

    def test_reversed_char_pair_inside_title_is_repaired(self):
        chars = _chars("محل بازدید تاریخ رودخانه کارشناس بازدیدکننده راننده", 40.0, 570.0, 140.0, 156.0)
        # جابه‌جایی دو نویسه «ی» و «د» در عنوان کارشناس، مانند فایل واقعی گزارش
        letters = [char["char"] for char in chars]
        title = list("کارشناسبازدید")
        start = next(
            (
                position
                for position in range(len(letters) - len(title))
                if letters[position : position + len(title)] == title
            ),
            None,
        )
        self.assertIsNotNone(start, "عنوان کارشناس در متن آزمایش پیدا نشد")
        # مانند فایل واقعی: ترتیب نویسه‌ها در متن استخراج‌شده معکوس است ولی چیدمان صفحه درست است
        last_y = start + len(title) - 2
        first, second = chars[last_y], chars[last_y + 1]
        first["char"], second["char"] = second["char"], first["char"]
        first["bbox"], second["bbox"] = second["bbox"], first["bbox"]
        self.assertEqual("".join(char["char"] for char in chars)[start : start + len(title)], "کارشناسبازددی")
        headers = _find_headers([], chars)
        self.assertIsNotNone(headers, "جابه‌جایی نویسه نباید تشخیص را بشکند")
        self.assertEqual(len(headers), 5)
