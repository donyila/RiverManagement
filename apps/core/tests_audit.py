"""ممیزی فنی جامع: فرم‌ها، تاریخ شمسی، پیوست‌ها، امنیت، جستجو، اکسل و پشتیبان‌گیری."""
import io
import shutil
import tempfile
import zipfile
from datetime import date

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from openpyxl import load_workbook

from apps.accounts.models import User
from apps.core import backup as backup_service
from apps.core.constants import JUDICIAL_STATUS_LABELS, OTHER_VALUE
from apps.core.jalali import jalali_str, jalali_year_bounds, parse_jalali
from apps.records.models import Announcement, Attachment, Inquiry, Judicial, Release, Samab, Visit

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"0" * 24

TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-audit-media-")
TEST_BACKUP_ROOT = tempfile.mkdtemp(prefix="river-audit-backups-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)
    shutil.rmtree(TEST_BACKUP_ROOT, ignore_errors=True)


def pdf(name="file.pdf"):
    return SimpleUploadedFile(name, PDF_BYTES, content_type="application/pdf")


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, BACKUP_ROOT=TEST_BACKUP_ROOT)
class AuditBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="mgr", password="ManagerPass123", role=User.Role.MANAGER, full_name="مدیر ممیز"
        )
        cls.user = User.objects.create_user(
            username="expert",
            password="ExpertPass123",
            role=User.Role.USER,
            full_name="کارشناس ممیز",
            allowed_sections=["announcement", "visit", "inquiry", "samab", "judicial", "release"],
            can_edit=True,
        )
        cls.viewer = User.objects.create_user(
            username="viewer",
            password="ViewerPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
            can_edit=False,
        )

    def login(self, user=None):
        self.client.force_login(user or self.user)


class FormAuditTests(AuditBase):
    """۱) ثبت، ویرایش و حذف در هر شش بخش + سایر + اعتبارسنجی عددی."""

    payloads = {
        "announcement": {
            "violator_name": "علی محمدی",
            "date": "1403/05/12",
            "river": "کارون",
            "utm_x": "456789",
            "utm_y": "3456789",
            "region": "منطقه یک",
            "violation_type": "ساخت و ساز",
            "issuer_name": "محمد رضایی",
            "archive_no": "A-100",
        },
        "visit": {
            "visit_location": "پل کارون",
            "date": "1403/06/01",
            "river": "اروند",
            "inspector_name": "کارشناس احمدی",
            "driver_name": "راننده محمدی",
            "archive_no": "V-1",
        },
        "inquiry": {
            "applicant_name": "شرکت آبزیان",
            "date": "1403/05/01",
            "river": "بهمنشیر",
            "region": "روستای ساحلی",
            "reference_authority": "محیط زیست",
            "samir_registered": "yes",
            "registered_by": "کارشناس ثبت",
            "archive_no": "I-5",
        },
        "samab": {
            "applicant_name": "متقاضی ساماب",
            "date": "1403/05/02",
            "river": "اروند صغیر",
            "region": "منطقه دو",
            "subscription_no": "12345",
            "opinion_no": "N-1",
            "registered_by": "کارشناس",
            "archive_no": "S-1",
        },
        "judicial": {
            "violator_name": "متخلف قضایی",
            "date": "1403/03/15",
            "river": "کارون",
            "region": "روستای شرقی",
            "violation_type": "تسطیح اراضی بستر",
            "statuses": ["ارجاع به حقوقی"],
            "archive_no": "J-9",
        },
        "release": {
            "violator_name": "متخلف آزادسازی",
            "date": "1403/04/10",
            "river": "کارون",
            "region": "روستای بستر",
            "violation_type": "کشت در بستر سیلابی",
            "released_area": "12.5",
            "registered_by": "کارشناس آزادسازی",
            "archive_no": "R-1",
        },
    }

    def test_each_section_create_edit_delete(self):
        self.login()
        models = {
            "announcement": Announcement,
            "visit": Visit,
            "inquiry": Inquiry,
            "samab": Samab,
            "judicial": Judicial,
            "release": Release,
        }
        for key, model in models.items():
            with self.subTest(section=key):
                payload = dict(self.payloads[key])
                response = self.client.post(reverse("record_create", args=[key]), payload)
                self.assertEqual(response.status_code, 302, f"{key} create failed: {response.context and response.context['form'].errors}")
                obj = model.objects.get()
                self.assertEqual(obj.created_by, self.user)
                # نمایش فهرست و جزئیات
                self.assertEqual(self.client.get(reverse("record_list", args=[key])).status_code, 200)
                self.assertEqual(self.client.get(reverse("record_detail", args=[key, obj.pk])).status_code, 200)
                # بازکردن فرم ویرایش و ذخیره بدون تغییر
                self.assertEqual(self.client.get(reverse("record_update", args=[key, obj.pk])).status_code, 200)
                response = self.client.post(reverse("record_update", args=[key, obj.pk]), payload)
                self.assertEqual(response.status_code, 302, f"{key} update failed")
                self.assertEqual(model.objects.count(), 1)
                obj.refresh_from_db()
                self.assertEqual(obj.updated_by, self.user)
                # حذف فقط با مدیر
                self.assertEqual(
                    self.client.post(reverse("record_delete", args=[key, obj.pk])).status_code, 403
                )
                self.client.force_login(self.manager)
                response = self.client.post(reverse("record_delete", args=[key, obj.pk]))
                self.assertEqual(response.status_code, 302)
                self.assertEqual(model.objects.count(), 0)
                self.client.force_login(self.user)

    def test_other_option_everywhere(self):
        self.login()
        for key in ("announcement", "visit", "inquiry", "samab", "judicial", "release"):
            with self.subTest(section=key):
                payload = dict(self.payloads[key])
                payload["river"] = OTHER_VALUE
                payload["river_other"] = "رودخانه جدید"
                if "violation_type" in payload:
                    payload["violation_type"] = OTHER_VALUE
                    payload["violation_type_other"] = "برداشت شن"
                response = self.client.post(reverse("record_create", args=[key]), payload)
                self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
                obj = {
                    "announcement": Announcement,
                    "visit": Visit,
                    "inquiry": Inquiry,
                    "samab": Samab,
                    "judicial": Judicial,
                    "release": Release,
                }[key].objects.get()
                self.assertEqual(obj.river, "رودخانه جدید")
                if hasattr(obj, "violation_type"):
                    self.assertEqual(obj.violation_type, "برداشت شن")
                # در ویرایش، مقدار سفارشی باید پیش‌انتخاب شود
                page = self.client.get(reverse("record_update", args=[key, obj.pk]))
                self.assertContains(page, "رودخانه جدید")
                obj.delete()

    def test_other_requires_text(self):
        self.login()
        payload = dict(self.payloads["announcement"], river=OTHER_VALUE, river_other="")
        response = self.client.post(reverse("record_create", args=["announcement"]), payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام رودخانه را وارد کنید")
        self.assertFalse(Announcement.objects.exists())

    def test_utm_validation(self):
        self.login()
        # UTM-X باید دقیقاً ۶ رقم صحیح باشد؛ اعشار، جداکننده، فاصله و علامت مجاز نیست
        invalid_x = (
            "abc",
            "12.345.67",
            "1e5",
            "12,5",
            "1,23,456",
            "45678",
            "4567890",
            "456.789",
            "456,789",
            "456789.0",
            "-456789",
            "456 789",
            "",
        )
        for value in invalid_x[:-1]:
            with self.subTest(utm_x=value):
                response = self.client.post(
                    reverse("record_create", args=["announcement"]),
                    dict(self.payloads["announcement"], utm_x=value),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "۶ رقم")
                self.assertFalse(Announcement.objects.exists())
        # خالی بودن UTM-X مجاز است (این فیلد اختیاری شده است)
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            dict(self.payloads["announcement"], utm_x=invalid_x[-1]),
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        blank = Announcement.objects.get()
        self.assertIsNone(blank.utm_x)
        self.assertEqual(int(blank.utm_y), 3456789)
        blank.delete()

        # UTM-Y باید دقیقاً ۷ رقم صحیح باشد
        for value in ("345678", "34567890", "3456.789", "۳۴۵۶۷۸٫۹", "۳٬۴۵۶٬۷۸۹", "3456789.0", "-3456789"):
            with self.subTest(utm_y=value):
                response = self.client.post(
                    reverse("record_create", args=["announcement"]),
                    dict(self.payloads["announcement"], utm_y=value),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "۷ رقم")
                self.assertFalse(Announcement.objects.exists())

        # ارقام فارسی پذیرفته و به عدد صحیح تبدیل می‌شوند
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            dict(self.payloads["announcement"], utm_x="۴۵۶۷۸۹", utm_y="۳۴۵۶۷۸۹"),
        )
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.latest("id")
        self.assertEqual(int(record.utm_x), 456789)
        self.assertEqual(int(record.utm_y), 3456789)
        # نمایش جزئیات بدون اعشار و جداکننده هزارگان
        detail = self.client.get(reverse("record_detail", args=["announcement", record.pk]))
        self.assertContains(detail, "۴۵۶۷۸۹")
        self.assertContains(detail, "۳۴۵۶۷۸۹")
        self.assertNotContains(detail, "۴۵۶,۷۸۹")
        # فرم ویرایش مقدار قبلی را به‌صورت عدد صحیح نشان می‌دهد (بدون ‎.0000)
        edit = self.client.get(reverse("record_update", args=["announcement", record.pk]))
        self.assertContains(edit, 'value="456789"')
        self.assertNotContains(edit, "456789.0000")
        # همان اعتبارسنجی در ویرایش
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            dict(self.payloads["announcement"], utm_x="456789.5"),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "۶ رقم")
        record.refresh_from_db()
        self.assertEqual(int(record.utm_x), 456789)
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            dict(self.payloads["announcement"], utm_x="654321", utm_y="9876543"),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(int(record.utm_x), 654321)
        self.assertEqual(int(record.utm_y), 9876543)

    def test_subscription_validation(self):
        self.login()
        for value in ("12.5", "abc", "-5"):
            with self.subTest(value=value):
                response = self.client.post(
                    reverse("record_create", args=["samab"]),
                    dict(self.payloads["samab"], subscription_no=value),
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(Samab.objects.exists())
        response = self.client.post(
            reverse("record_create", args=["samab"]),
            dict(self.payloads["samab"], subscription_no="۱۲۳۴۵"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Samab.objects.get().subscription_no, 12345)
        # عدد بسیار بزرگ نباید خطای ۵۰۰ بدهد
        response = self.client.post(
            reverse("record_create", args=["samab"]),
            dict(self.payloads["samab"], subscription_no="9" * 30),
        )
        self.assertIn(response.status_code, (200, 302))
        if response.status_code == 200:
            self.assertEqual(Samab.objects.count(), 1)

    def test_utm_export_without_separators(self):
        self.login()
        self.client.post(
            reverse("record_create", args=["announcement"]), self.payloads["announcement"]
        )
        response = self.client.get(reverse("record_export", args=["announcement"]))
        sheet = load_workbook(io.BytesIO(response.content)).active
        headers = [cell.value for cell in sheet[1]]
        x_cell = sheet.cell(row=2, column=headers.index("UTM-X") + 1)
        y_cell = sheet.cell(row=2, column=headers.index("UTM-Y") + 1)
        self.assertEqual(x_cell.value, "456789")
        self.assertEqual(y_cell.value, "3456789")
        self.assertEqual(x_cell.number_format, "@")
        self.assertEqual(y_cell.number_format, "@")

    def test_samab_optional_subscription_and_areas(self):
        self.login()
        empty = {
            "subscription_no": "",
            "total_area": "",
            "flood_plain_area": "",
            "quantitative_buffer_area": "",
            "qualitative_buffer_area": "",
            "outside_buffer_area": "",
        }
        response = self.client.post(
            reverse("record_create", args=["samab"]), dict(self.payloads["samab"], **empty)
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record = Samab.objects.get()
        self.assertIsNone(record.subscription_no)
        for name in ("total_area", "flood_plain_area", "quantitative_buffer_area", "qualitative_buffer_area", "outside_buffer_area"):
            self.assertIsNone(getattr(record, name))
        # صفحه جزئیات و فرم ویرایش با مقادیر خالی
        self.assertEqual(self.client.get(reverse("record_detail", args=["samab", record.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse("record_update", args=["samab", record.pk])).status_code, 200)

        # ثبت مقادیر اعشاری (با ارقام فارسی) و شماره اشتراک
        values = {
            "subscription_no": "۱۲۳۴۵",
            "total_area": "۱۲.۵",
            "flood_plain_area": "۳٫۲۵",
            "quantitative_buffer_area": "1.5",
            "qualitative_buffer_area": "2.75",
            "outside_buffer_area": "0",
        }
        response = self.client.post(
            reverse("record_update", args=["samab", record.pk]), dict(self.payloads["samab"], **values)
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record.refresh_from_db()
        self.assertEqual(record.subscription_no, 12345)
        self.assertEqual(str(record.total_area), "12.50")
        self.assertEqual(str(record.flood_plain_area), "3.25")
        self.assertEqual(str(record.quantitative_buffer_area), "1.50")
        self.assertEqual(str(record.qualitative_buffer_area), "2.75")
        self.assertEqual(str(record.outside_buffer_area), "0.00")
        # نمایش در صفحه جزئیات و فرم ویرایش
        detail = self.client.get(reverse("record_detail", args=["samab", record.pk]))
        self.assertContains(detail, "مساحت کل")
        self.assertContains(detail, "خارج از بستر و حریم")
        edit = self.client.get(reverse("record_update", args=["samab", record.pk]))
        self.assertContains(edit, 'value="12.50"')
        self.assertContains(edit, 'value="12345"')

        # مقدار منفی پذیرفته نمی‌شود
        response = self.client.post(
            reverse("record_update", args=["samab", record.pk]),
            dict(self.payloads["samab"], **dict(values, total_area="-1")),
        )
        self.assertEqual(response.status_code, 200)
        record.refresh_from_db()
        self.assertEqual(str(record.total_area), "12.50")

    def test_samab_legacy_record_edit_keeps_data(self):
        self.login()
        legacy = Samab.objects.create(
            applicant_name="رکورد قبلی", date=date(2024, 7, 1), river="اروند",
            subscription_no=99887, opinion_no="N-9", registered_by="کارشناس",
            archive_no="S-9", created_by=self.user,
        )
        response = self.client.get(reverse("record_update", args=["samab", legacy.pk]))
        self.assertEqual(response.status_code, 200)
        payload = dict(
            self.payloads["samab"],
            applicant_name="رکورد قبلی",
            subscription_no="۹۹۸۸۷",
            opinion_no="N-9",
            registered_by="کارشناس",
            archive_no="S-9",
        )
        response = self.client.post(reverse("record_update", args=["samab", legacy.pk]), payload)
        self.assertEqual(response.status_code, 302)
        legacy.refresh_from_db()
        self.assertEqual(legacy.subscription_no, 99887)
        self.assertEqual(legacy.opinion_no, "N-9")
        self.assertIsNone(legacy.total_area)

    def test_release_area_validation(self):
        self.login()
        for value in ("abc", "-1", "12.5.5"):
            with self.subTest(value=value):
                response = self.client.post(
                    reverse("record_create", args=["release"]),
                    dict(self.payloads["release"], released_area=value),
                )
                self.assertEqual(response.status_code, 200)
                self.assertFalse(Release.objects.exists())
        response = self.client.post(
            reverse("record_create", args=["release"]),
            dict(self.payloads["release"], released_area="۱۲٫۵۰"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(str(Release.objects.get().released_area), "12.50")


class DateAuditTests(AuditBase):
    """۲) صحت تبدیل تاریخ شمسی، کبیسه، پایان اسفند، فیلتر سال و بازه."""

    def test_conversion_edge_cases(self):
        cases = {
            "1403/12/30": date(2025, 3, 20),  # ۱۴۰۳ کبیسه است
            "1402/12/29": date(2024, 3, 19),
            "1403/01/01": date(2024, 3, 20),
            "1403/06/31": date(2024, 9, 21),
            "1403/07/01": date(2024, 9, 22),
            "1400/01/01": date(2021, 3, 21),
        }
        for jalali, expected in cases.items():
            with self.subTest(jalali=jalali):
                self.assertEqual(parse_jalali(jalali), expected)
        for invalid in ("1402/12/30", "1403/13/01", "1403/00/10", "1403/07/31"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(Exception):
                    parse_jalali(invalid)

    def test_stored_date_and_display(self):
        self.login()
        self.client.post(
            reverse("record_create", args=["announcement"]),
            dict(FormAuditTests.payloads["announcement"], date="1403/12/30"),
        )
        record = Announcement.objects.get()
        self.assertEqual(record.date, date(2025, 3, 20))
        self.assertEqual(jalali_str(record.date), "۱۴۰۳/۱۲/۳۰")

    def test_year_and_range_filters(self):
        self.login()
        for jalali in ("1402/12/29", "1403/01/01", "1403/12/30", "1404/01/01"):
            self.client.post(
                reverse("record_create", args=["announcement"]),
                dict(FormAuditTests.payloads["announcement"], date=jalali),
            )
        self.assertEqual(Announcement.objects.count(), 4)

        response = self.client.get(reverse("search"), {"year": "1403"})
        self.assertEqual(len(response.context["results"]), 2)
        start, end = jalali_year_bounds(1403)
        self.assertEqual(start, date(2024, 3, 20))
        self.assertEqual(end, date(2025, 3, 21))

        response = self.client.get(
            reverse("search"), {"date_from": "1403/01/01", "date_to": "1403/12/30"}
        )
        self.assertEqual(len(response.context["results"]), 2)

        response = self.client.get(reverse("search"), {"date_from": "۱۴۰۳/۱۲/۳۰", "date_to": "۱۴۰۳/۱۲/۳۰"})
        self.assertEqual(len(response.context["results"]), 1)

        response = self.client.get(reverse("record_list", args=["announcement"]), {"year": "1402"})
        self.assertEqual(len(response.context["records"]), 1)

    def test_excel_dates_match_entered_jalali(self):
        self.login()
        for jalali in ("1403/12/30", "1402/12/29"):
            self.client.post(
                reverse("record_create", args=["announcement"]),
                dict(FormAuditTests.payloads["announcement"], date=jalali),
            )
        response = self.client.get(reverse("record_export", args=["announcement"]))
        workbook = load_workbook(io.BytesIO(response.content))
        sheet = workbook.active
        values = {sheet.cell(row=row, column=3).value for row in range(2, sheet.max_row + 1)}
        self.assertEqual(values, {"1403/12/30", "1402/12/29"})


class AttachmentAuditTests(AuditBase):
    """۳) پیوست چندگانه، دانلود، دسترسی غیرمجاز، حذف رکورد، حجم و نوع فایل."""

    def create_with_files(self, files):
        return self.client.post(
            reverse("record_create", args=["announcement"]),
            dict(FormAuditTests.payloads["announcement"], files=files),
        )

    def test_multiple_upload_and_download(self):
        self.login()
        response = self.create_with_files([pdf("a.pdf"), pdf("b.pdf"), SimpleUploadedFile("c.png", PNG_BYTES, content_type="image/png")])
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(record.attachments.count(), 3)
        for attachment in record.attachments.all():
            self.assertTrue(attachment.file.storage.exists(attachment.file.name))
            download = self.client.get(reverse("attachment_download", args=[attachment.pk]))
            self.assertEqual(download.status_code, 200)
            self.assertIn("attachment", download["Content-Disposition"])
            self.assertEqual(download["X-Content-Type-Options"], "nosniff")

    def test_outsider_and_anonymous_cannot_download(self):
        self.login()
        self.create_with_files([pdf()])
        attachment = Attachment.objects.get()
        self.client.force_login(self.viewer)  # فقط بازدید مجاز است
        self.assertEqual(self.client.get(reverse("attachment_download", args=[attachment.pk])).status_code, 403)

        self.client.logout()
        response = self.client.get(reverse("attachment_download", args=[attachment.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/login/"), response["Location"])
        self.assertIn("next=", response["Location"])

    def test_direct_media_url_is_not_served(self):
        self.login()
        self.create_with_files([pdf()])
        attachment = Attachment.objects.get()
        url = f"/media/{attachment.file.name}"
        self.assertEqual(self.client.get(url).status_code, 404)
        url2 = attachment.file.url
        self.assertEqual(self.client.get(url2).status_code, 404)

    def test_delete_record_removes_files(self):
        self.login()
        self.create_with_files([pdf("x.pdf")])
        record = Announcement.objects.get()
        attachment = record.attachments.get()
        storage, name = attachment.file.storage, attachment.file.name
        self.assertTrue(storage.exists(name))
        self.client.force_login(self.manager)
        self.client.post(reverse("record_delete", args=["announcement", record.pk]))
        self.assertFalse(Announcement.objects.exists())
        self.assertFalse(Attachment.objects.exists())
        self.assertFalse(storage.exists(name))

    def test_type_and_size_validation(self):
        self.login()
        bad = SimpleUploadedFile("malware.exe", b"MZ\x90\x00", content_type="application/octet-stream")
        response = self.create_with_files([bad])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مجاز نیست")

        fake = SimpleUploadedFile("fake.pdf", b"<html>not a pdf</html>", content_type="application/pdf")
        response = self.create_with_files([fake])
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "هم‌خوانی ندارد")

        empty = SimpleUploadedFile("empty.pdf", b"", content_type="application/pdf")
        response = self.create_with_files([empty])
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Announcement.objects.exists())

        with override_settings(MAX_ATTACHMENT_SIZE=100, MAX_ATTACHMENT_SIZE_MB=1):
            big = SimpleUploadedFile("big.pdf", PDF_BYTES + b"0" * 300, content_type="application/pdf")
            response = self.create_with_files([big])
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "بیش از حد مجاز")
        self.assertFalse(Announcement.objects.exists())

    def test_remove_attachment_on_edit(self):
        self.login()
        self.create_with_files([pdf("keep.pdf"), pdf("drop.pdf")])
        record = Announcement.objects.get()
        drop = record.attachments.get(original_name="drop.pdf")
        name = drop.file.name
        storage = drop.file.storage
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            dict(FormAuditTests.payloads["announcement"], remove_attachments=[str(drop.pk)]),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(record.attachments.count(), 1)
        self.assertFalse(storage.exists(name))


class SecurityAuditTests(AuditBase):
    """۴) دسترسی‌ها، CSRF، اعتبارسنجی سمت سرور و تنظیمات امنیتی."""

    def test_section_permissions(self):
        self.client.force_login(self.viewer)
        for section in ("announcement", "inquiry", "samab", "judicial", "release"):
            self.assertEqual(self.client.get(reverse("record_list", args=[section])).status_code, 403)
        self.assertEqual(self.client.get(reverse("record_list", args=["visit"])).status_code, 200)
        self.assertEqual(
            self.client.post(reverse("record_create", args=["visit"]), {}).status_code, 403
        )
        for url in (reverse("backup_list"), reverse("audit_log"), reverse("user_list")):
            self.assertIn(self.client.get(url).status_code, (302, 403))

    def test_dashboard_hides_inaccessible_sections(self):
        self.client.force_login(self.viewer)
        response = self.client.get(reverse("dashboard"))
        keys = {card["key"] for card in response.context["cards"]}
        self.assertEqual(keys, {"visit"})
        self.assertEqual(self.client.get(reverse("search"), {"q": "x"}).status_code, 200)

    def test_delete_requires_manager_post(self):
        from datetime import date as d

        record = Visit.objects.create(visit_location="x", date=d(2024, 1, 1), river="کارون")
        self.client.force_login(self.viewer)
        self.assertEqual(self.client.post(reverse("record_delete", args=["visit", record.pk])).status_code, 403)
        self.assertTrue(Visit.objects.filter(pk=record.pk).exists())

    def test_csrf_protection(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.manager)
        response = client.post(
            reverse("record_create", args=["announcement"]), FormAuditTests.payloads["announcement"]
        )
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Announcement.objects.exists())
        # دریافت فرم و استفاده از توکن کار می‌کند
        page = client.get(reverse("record_create", args=["announcement"]))
        token = page.cookies["csrftoken"].value
        response = client.post(
            reverse("record_create", args=["announcement"]),
            dict(FormAuditTests.payloads["announcement"], csrfmiddlewaretoken=token),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Announcement.objects.count(), 1)

    def test_server_side_validation_cannot_be_bypassed(self):
        self.login()
        payload = dict(FormAuditTests.payloads["announcement"])
        payload.pop("violator_name")
        response = self.client.post(reverse("record_create", args=["announcement"]), payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Announcement.objects.exists())

        payload = dict(FormAuditTests.payloads["announcement"], river="رودخانه ناموجود")
        response = self.client.post(reverse("record_create", args=["announcement"]), payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Announcement.objects.exists())

    def test_security_settings(self):
        self.assertTrue(settings.SESSION_COOKIE_HTTPONLY)
        self.assertTrue(settings.SECURE_CONTENT_TYPE_NOSNIFF)
        self.assertEqual(settings.X_FRAME_OPTIONS, "SAMEORIGIN")
        self.assertTrue(len(settings.SECRET_KEY) >= 20)
        self.assertNotEqual(settings.SECRET_KEY, "change-me-in-production-insecure-key")
        self.assertEqual(settings.PASSWORD_HASHERS[0], "django.contrib.auth.hashers.PBKDF2PasswordHasher")

    def test_unknown_section_is_404(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get("/records/unknown/").status_code, 404)

    def test_backup_download_path_traversal(self):
        self.client.force_login(self.manager)
        self.assertEqual(self.client.get("/backup/..%2F..%2Fetc%2Fpasswd/download/").status_code, 404)


class SearchExcelAuditTests(AuditBase):
    """۵) همه فیلترها، حروف عربی/فارسی/نیم‌فاصله، خروجی همه بخش‌ها و تطبیق تعداد."""

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.data = [
            Announcement.objects.create(
                violator_name="حسين كاظمي", date=date(2024, 5, 1), river="کارون", region="روستای یک",
                utm_x=1, utm_y=2, violation_type="ساخت و ساز", archive_no="A-1",
                created_by=cls.manager, issuer_name="صادرکننده الف",
            ),
            Announcement.objects.create(
                violator_name="علی رضایی", date=date(2023, 6, 1), river="اروند", region="روستای دو",
                utm_x=1, utm_y=2, violation_type="کشت در بستر سیلابی", archive_no="A-2",
                created_by=cls.user,
            ),
            Visit.objects.create(
                visit_location="پل کارون", date=date(2024, 6, 10), river="کارون",
                inspector_name="کارشناس الف", archive_no="V-1", created_by=cls.user,
            ),
            Inquiry.objects.create(
                applicant_name="شرکت آبزیان", date=date(2024, 6, 11), river="بهمنشیر",
                region="ساحلی", reference_authority="محیط زیست", samir_registered=True,
                registered_by="کارشناس ثبت", archive_no="I-1", created_by=cls.user,
            ),
            Inquiry.objects.create(
                applicant_name="شخص حقیقی", date=date(2024, 6, 12), river="کارون",
                region="ساحلی", samir_registered=False, archive_no="I-2", created_by=cls.user,
            ),
            Samab.objects.create(
                applicant_name="متقاضی ساماب", date=date(2024, 7, 1), river="اروند",
                subscription_no=99887, opinion_no="N-1", archive_no="S-1", created_by=cls.user,
            ),
            Judicial.objects.create(
                violator_name="متخلف قضایی", date=date(2024, 8, 1), river="بهمنشیر",
                violation_type="ساخت و ساز", last_status="منتهی به رفع تصرف",
                archive_no="J-1", created_by=cls.user,
            ),
            Release.objects.create(
                violator_name="متخلف آزادسازی", date=date(2024, 9, 1), river="کارون",
                violation_type="تسطیح اراضی بستر", released_area=12.5,
                registered_by="کارشناس آزادسازی", archive_no="R-1", created_by=cls.user,
            ),
        ]

    def setUp(self):
        self.client.force_login(self.manager)

    def results(self, **params):
        response = self.client.get(reverse("search"), params)
        self.assertEqual(response.status_code, 200)
        return response.context["results"]

    def test_every_filter(self):
        cases = {
            "q": ({"q": "کارشناس"}, 3),
            "violator": ({"violator": "متخلف"}, 2),
            "applicant": ({"applicant": "متقاضی"}, 1),
            "river": ({"river": "کارون"}, 4),
            "region": ({"region": "ساحلی"}, 2),
            "violation_type": ({"violation_type": "ساخت و ساز"}, 2),
            "year": ({"year": "1403"}, 7),
            "date_from/to": ({"date_from": "1403/06/01", "date_to": "1403/07/31"}, 1),
            "archive_no": ({"archive_no": "A-"}, 2),
            "creator": ({"creator": "کارشناس ممیز"}, 7),
            "last_status": ({"last_status": "رفع تصرف"}, 1),
            "samir": ({"samir": "no"}, 1),
            "subscription_no": ({"subscription_no": "۹۹۸۸۷"}, 1),
        }
        for label, (params, expected) in cases.items():
            with self.subTest(filter=label):
                found = self.results(**params)
                self.assertEqual(
                    len(found), expected, f"{params} -> {[item['section']['key'] for item in found]}"
                )

    def test_persian_arabic_and_nim_fasele(self):
        Announcement.objects.create(
            violator_name="نیمه‌کاره", date=date(2024, 1, 1), river="کارون",
            utm_x=1, utm_y=2, violation_type="ساخت و ساز",
        )
        def records(**params):
            return [item for item in self.results(**params) if item.get("kind") == "record"]

        self.assertEqual(len(records(q="حسین کاظمی")), 1)  # ی/ک فارسی در ورودی، عربی در داده
        self.assertEqual(len(records(q="نيمه کاره")), 1)  # نیم‌فاصله و ی عربی
        self.assertEqual(len(records(q="نیمه کاره")), 1)
        self.assertEqual(len(records(q="نیمهکاره")), 0)
        self.assertEqual(len(records(q="علي")), 1)
        self.assertEqual(len(records(q="كشت")), 1)

    def test_section_scoped_search(self):
        results = self.results(section="judicial", q="متخلف")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["section"]["key"], "judicial")

    def test_all_six_exports_match_database(self):
        sections = {
            "announcement": Announcement,
            "visit": Visit,
            "inquiry": Inquiry,
            "samab": Samab,
            "judicial": Judicial,
            "release": Release,
        }
        for key, model in sections.items():
            with self.subTest(section=key):
                db_count = model.objects.count()
                response = self.client.get(reverse("record_export", args=[key]))
                self.assertEqual(response.status_code, 200)
                workbook = load_workbook(io.BytesIO(response.content))
                sheet = workbook.active
                self.assertTrue(sheet.sheet_view.rightToLeft)
                self.assertEqual(sheet.freeze_panes, "A2")
                self.assertIsNotNone(sheet.auto_filter.ref)
                self.assertEqual(sheet.max_row - 1, db_count, f"{key}: excel rows != db")
                self.assertTrue(all(cell.value for cell in sheet[1]))
                # ردیف‌ها ۱..n هستند
                numbers = [sheet.cell(row=row, column=1).value for row in range(2, sheet.max_row + 1)]
                self.assertEqual(numbers, list(range(1, db_count + 1)))

    def test_filtered_export_and_numeric_cells(self):
        response = self.client.get(reverse("record_export", args=["release"]), {"river": "کارون"})
        workbook = load_workbook(io.BytesIO(response.content))
        sheet = workbook.active
        self.assertEqual(sheet.max_row, 2)
        area_column = [cell.value for cell in sheet[1]].index("مساحت آزادسازی شده (هکتار)") + 1
        self.assertEqual(sheet.cell(row=2, column=area_column).value, 12.5)

        response = self.client.get(reverse("record_export", args=["samab"]))
        sheet = load_workbook(io.BytesIO(response.content)).active
        sub_column = [cell.value for cell in sheet[1]].index("شماره اشتراک") + 1
        self.assertEqual(sheet.cell(row=2, column=sub_column).value, 99887)

    def test_full_report_export(self):
        response = self.client.get(reverse("report_export"), {"section": "all"})
        self.assertEqual(response.status_code, 200)
        workbook = load_workbook(io.BytesIO(response.content))
        self.assertEqual(len(workbook.sheetnames), 7)  # خلاصه + شش بخش
        total_rows = sum(workbook[name].max_row - 1 for name in workbook.sheetnames[1:])
        self.assertEqual(total_rows, 8)
        summary = workbook["خلاصه گزارش"]
        values = {summary.cell(row=row, column=1).value: summary.cell(row=row, column=2).value for row in range(1, summary.max_row + 1)}
        self.assertEqual(values["مجموع رکوردها"], 8)

    def test_report_page_counts_match(self):
        response = self.client.get(reverse("reports"), {"river": "کارون"})
        self.assertEqual(response.context["total"], 4)
        for item in response.context["summary"]:
            self.assertEqual(item["count"], item["section"]["model"].objects.filter(river="کارون").count())


class BackupAuditTests(AuditBase):
    """۶) پشتیبان‌گیری، بازیابی، مقایسه تعداد و تأیید مدیر."""

    def setUp(self):
        self.client.force_login(self.manager)
        self.client.post(
            reverse("record_create", args=["announcement"]),
            dict(FormAuditTests.payloads["announcement"], files=[pdf("a.pdf"), pdf("b.pdf")]),
        )
        self.client.post(reverse("record_create", args=["release"]), FormAuditTests.payloads["release"])

    def test_backup_restore_roundtrip(self):
        self.assertEqual(Announcement.objects.count(), 1)
        self.assertEqual(Release.objects.count(), 1)
        attachments = list(Attachment.objects.all())
        self.assertEqual(len(attachments), 2)
        names = [att.file.name for att in attachments]

        response = self.client.post(reverse("backup_create"), {"note": "ممیزی"})
        self.assertEqual(response.status_code, 302)
        backups = backup_service.list_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0]["records"], 2)
        self.assertEqual(backups[0]["attachments"], 2)
        path = backup_service.safe_backup_path(backups[0]["name"])
        with zipfile.ZipFile(path) as archive:
            members = archive.namelist()
        self.assertIn("database.json", members)
        for name in names:
            self.assertIn(f"media/{name}", members)

        # شبیه‌سازی از دست رفتن داده
        for att in Attachment.objects.all():
            att.file.storage.delete(att.file.name)
        Attachment.objects.all().delete()
        Announcement.objects.all().delete()
        Release.objects.all().delete()
        self.assertEqual(Announcement.objects.count(), 0)

        with open(path, "rb") as handle:
            upload = SimpleUploadedFile("restore.zip", handle.read(), content_type="application/zip")
        response = self.client.post(reverse("backup_restore"), {"backup_file": upload})
        self.assertEqual(response.status_code, 302)

        self.assertEqual(Announcement.objects.count(), 1)
        self.assertEqual(Release.objects.count(), 1)
        self.assertEqual(Attachment.objects.count(), 2)
        for name in names:
            self.assertTrue(Attachment.objects.get(file=name).file.storage.exists(name))
        # پشتیبان ایمنی پیش از بازیابی ساخته شده است
        self.assertGreaterEqual(len(backup_service.list_backups()), 2)
        from apps.core.models import AuditLog

        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.RESTORE).exists())

    def test_restore_requires_manager_and_post(self):
        self.client.post(reverse("backup_create"), {})
        path = backup_service.safe_backup_path(backup_service.list_backups()[0]["name"])
        with open(path, "rb") as handle:
            content = handle.read()

        self.client.force_login(self.user)
        upload = SimpleUploadedFile("restore.zip", content, content_type="application/zip")
        self.assertEqual(self.client.post(reverse("backup_restore"), {"backup_file": upload}).status_code, 403)

        self.client.force_login(self.manager)
        self.assertEqual(self.client.get(reverse("backup_restore")).status_code, 405)
        self.assertEqual(Announcement.objects.count(), 1)

    def test_invalid_backup_rejected(self):
        upload = SimpleUploadedFile("bad.zip", b"not a zip", content_type="application/zip")
        response = self.client.post(reverse("backup_restore"), {"backup_file": upload})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Announcement.objects.count(), 1)

        upload = SimpleUploadedFile("bad.txt", b"not a zip", content_type="text/plain")
        self.assertEqual(self.client.post(reverse("backup_restore"), {"backup_file": upload}).status_code, 302)
        self.assertEqual(Announcement.objects.count(), 1)


class LiveSmokeTests(AuditBase):
    """بررسی صفحه‌های اصلی برای خطای ۵۰۰ و رندر قالب."""

    def test_pages_render(self):
        self.client.force_login(self.manager)
        urls = [
            reverse("dashboard"),
            reverse("stats"),
            reverse("search"),
            reverse("reports"),
            reverse("audit_log"),
            reverse("backup_list"),
            reverse("user_list"),
            reverse("record_list", args=["announcement"]),
            reverse("record_create", args=["announcement"]),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200, url)

    def test_login_flow(self):
        response = self.client.get("/login/")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام کاربری")
        response = self.client.post("/login/", {"username": "expert", "password": "wrong"})
        self.assertEqual(response.status_code, 200)
        response = self.client.post("/login/", {"username": "expert", "password": "ExpertPass123"})
        self.assertEqual(response.status_code, 302)


class RequestedFixesAuditTests(AuditBase):
    """۷) اختیاری شدن UTM، گزینه جدید نوع تخلف و وضعیت چندگانه اقدامات قضایی."""

    NEW_VIOLATION = "تصرف بستر و حریم رودخانه"

    def announcement_payload(self, **overrides):
        data = dict(FormAuditTests.payloads["announcement"])
        data.update(overrides)
        return data

    def judicial_payload(self, **overrides):
        data = dict(FormAuditTests.payloads["judicial"])
        data.update(overrides)
        return data

    def create_judicial(self, **overrides):
        return self.client.post(
            reverse("record_create", args=["judicial"]), self.judicial_payload(**overrides)
        )

    # ------------------------------------------------------- UTM اختیاری
    def test_create_announcement_without_coordinates(self):
        self.login()
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(utm_x="", utm_y=""),
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record = Announcement.objects.get()
        self.assertIsNone(record.utm_x)
        self.assertIsNone(record.utm_y)
        self.assertEqual(
            self.client.get(reverse("record_detail", args=["announcement", record.pk])).status_code, 200
        )
        self.assertEqual(
            self.client.get(reverse("record_update", args=["announcement", record.pk])).status_code, 200
        )

    def test_create_with_only_one_coordinate(self):
        self.login()
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(utm_y=""),
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        first = Announcement.objects.get()
        self.assertEqual(int(first.utm_x), 456789)
        self.assertIsNone(first.utm_y)

        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(utm_x=""),
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        second = Announcement.objects.exclude(pk=first.pk).get()
        self.assertIsNone(second.utm_x)
        self.assertEqual(int(second.utm_y), 3456789)

    def test_both_coordinates_accepted(self):
        self.login()
        response = self.client.post(
            reverse("record_create", args=["announcement"]), self.announcement_payload()
        )
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(int(record.utm_x), 456789)
        self.assertEqual(int(record.utm_y), 3456789)

    def test_invalid_digits_and_decimals_rejected(self):
        self.login()
        for value in ("12345", "1234567", "456789.5", "456,789", "-456789", "456 789"):
            with self.subTest(utm_x=value):
                response = self.client.post(
                    reverse("record_create", args=["announcement"]),
                    self.announcement_payload(utm_x=value),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "۶ رقم")
                self.assertFalse(Announcement.objects.exists())
        for value in ("345678", "34567890", "3456789.5", "۳٬۴۵۶٬۷۸۹"):
            with self.subTest(utm_y=value):
                response = self.client.post(
                    reverse("record_create", args=["announcement"]),
                    self.announcement_payload(utm_y=value),
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, "۷ رقم")
                self.assertFalse(Announcement.objects.exists())

    def test_edit_announcement_without_coordinates(self):
        self.login()
        self.client.post(reverse("record_create", args=["announcement"]), self.announcement_payload())
        record = Announcement.objects.get()
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            self.announcement_payload(utm_x="", utm_y=""),
        )
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record.refresh_from_db()
        self.assertIsNone(record.utm_x)
        self.assertIsNone(record.utm_y)

    def test_blank_coordinates_in_excel(self):
        self.login()
        self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(utm_x="", utm_y=""),
        )
        response = self.client.get(reverse("record_export", args=["announcement"]))
        sheet = load_workbook(io.BytesIO(response.content)).active
        headers = [cell.value for cell in sheet[1]]
        x_cell = sheet.cell(row=2, column=headers.index("UTM-X") + 1)
        y_cell = sheet.cell(row=2, column=headers.index("UTM-Y") + 1)
        self.assertIn(x_cell.value, (None, ""))
        self.assertIn(y_cell.value, (None, ""))
        self.assertEqual(x_cell.number_format, "@")
        self.assertEqual(y_cell.number_format, "@")

    # ------------------------------------------------- گزینه جدید نوع تخلف
    def test_new_violation_option_and_previous_options(self):
        self.login()
        page = self.client.get(reverse("record_create", args=["announcement"]))
        self.assertContains(page, self.NEW_VIOLATION)
        for label in (
            "ساخت و ساز",
            "احداث حوضچه پرورش آبزیان",
            "کشت در بستر سیلابی",
            "تسطیح اراضی بستر",
            "فعالیت غیر مجاز در بستر سیلابی",
        ):
            with self.subTest(label=label):
                self.assertContains(page, label)

        models = {"announcement": Announcement, "judicial": Judicial, "release": Release}
        for key, model in models.items():
            with self.subTest(section=key):
                payload = dict(FormAuditTests.payloads[key], violation_type=self.NEW_VIOLATION)
                response = self.client.post(reverse("record_create", args=[key]), payload)
                self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
                obj = model.objects.latest("id")
                self.assertEqual(obj.violation_type, self.NEW_VIOLATION)
                detail = self.client.get(reverse("record_detail", args=[key, obj.pk]))
                self.assertContains(detail, self.NEW_VIOLATION)

        search_page = self.client.get(reverse("search"), {"violation_type": self.NEW_VIOLATION})
        self.assertContains(search_page, self.NEW_VIOLATION)
        self.assertEqual(len(search_page.context["results"]), 3)

    # ------------------------------------- وضعیت چندگانه اقدامات قضایی
    def test_nine_checkboxes_in_priority_order(self):
        self.login()
        page = self.client.get(reverse("record_create", args=["judicial"]))
        html = page.content.decode()
        self.assertEqual(html.count('name="statuses"'), 9)
        positions = [html.index('value="%s"' % label) for label in JUDICIAL_STATUS_LABELS]
        self.assertEqual(positions, sorted(positions))
        self.assertContains(page, "شرح سایر وضعیت‌ها")

    def test_multiple_statuses_saved_and_last_status_by_priority(self):
        self.login()
        selected = ["صدور اخطاریه", "ارجاع به دادستان", "آزادسازی"]
        response = self.create_judicial(statuses=selected)
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record = Judicial.objects.get()
        self.assertEqual(record.statuses, "صدور اخطاریه,ارجاع به دادستان,آزادسازی")
        self.assertEqual(record.last_status, "آزادسازی")
        listing = self.client.get(reverse("record_list", args=["judicial"]))
        self.assertContains(listing, "آزادسازی")
        detail = self.client.get(reverse("record_detail", args=["judicial", record.pk]))
        self.assertContains(detail, "صدور اخطاریه، ارجاع به دادستان، آزادسازی")

        response = self.client.post(
            reverse("record_update", args=["judicial", record.pk]),
            self.judicial_payload(statuses=["حکم دادستانی", "ارجاع به دادسرا"]),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.last_status, "ارجاع به دادسرا")

    def test_other_has_highest_priority_and_keeps_description(self):
        self.login()
        response = self.create_judicial(statuses=["آزادسازی", "سایر"], other_status="توافق با مالک")
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record = Judicial.objects.get()
        self.assertEqual(record.last_status, "سایر")
        self.assertEqual(record.other_status, "توافق با مالک")
        detail = self.client.get(reverse("record_detail", args=["judicial", record.pk]))
        self.assertContains(detail, "توافق با مالک")

    def test_other_requires_description(self):
        self.login()
        response = self.create_judicial(statuses=["سایر"], other_status="")
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "شرح سایر وضعیت‌ها")
        self.assertFalse(Judicial.objects.exists())

    def test_unchecking_other_clears_description(self):
        self.login()
        self.create_judicial(statuses=["آزادسازی", "سایر"], other_status="توافق با مالک")
        record = Judicial.objects.get()
        response = self.client.post(
            reverse("record_update", args=["judicial", record.pk]),
            self.judicial_payload(statuses=["آزادسازی"], other_status="توافق با مالک"),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.other_status, "")
        self.assertEqual(record.last_status, "آزادسازی")

    def test_edit_form_restores_checked_options(self):
        self.login()
        record = Judicial.objects.create(
            violator_name="متخلف", date=date(2024, 1, 1), river="کارون",
            violation_type="ساخت و ساز", statuses="صدور اخطاریه,آزادسازی",
            last_status="آزادسازی", created_by=self.user,
        )
        page = self.client.get(reverse("record_update", args=["judicial", record.pk]))
        html = page.content.decode()
        self.assertIn('id="id_statuses_0"', html)
        self.assertIn('id="id_statuses_6"', html)
        self.assertEqual(html.count("checked"), 2)
        self.assertIn('value="صدور اخطاریه"', html)
        self.assertIn('value="آزادسازی"', html)

    def test_no_status_selected(self):
        self.login()
        response = self.create_judicial(statuses=[])
        self.assertEqual(response.status_code, 302, response.context and response.context["form"].errors)
        record = Judicial.objects.get()
        self.assertEqual(record.last_status, "")
        self.assertEqual(record.statuses, "")
        self.assertEqual(
            self.client.get(reverse("record_detail", args=["judicial", record.pk])).status_code, 200
        )

    def test_legacy_status_is_preserved_and_editable(self):
        self.login()
        legacy = Judicial.objects.create(
            violator_name="سابقه قدیمی", date=date(2024, 2, 1), river="اروند",
            violation_type="کشت در بستر سیلابی", last_status="در جریان رسیدگی",
            created_by=self.user,
        )
        listing = self.client.get(reverse("record_list", args=["judicial"]))
        self.assertContains(listing, "در جریان رسیدگی")
        detail = self.client.get(reverse("record_detail", args=["judicial", legacy.pk]))
        self.assertContains(detail, "در جریان رسیدگی")

        page = self.client.get(reverse("record_update", args=["judicial", legacy.pk]))
        html = page.content.decode()
        self.assertIn('value="سایر"', html)
        self.assertContains(page, "در جریان رسیدگی")
        self.assertEqual(html.count("checked"), 1)

        response = self.client.post(
            reverse("record_update", args=["judicial", legacy.pk]),
            self.judicial_payload(statuses=["آزادسازی"]),
        )
        self.assertEqual(response.status_code, 302)
        legacy.refresh_from_db()
        self.assertEqual(legacy.last_status, "آزادسازی")
        self.assertEqual(legacy.other_status, "")
