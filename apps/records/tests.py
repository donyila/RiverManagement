"""تست‌های خودکار شش بخش اطلاعاتی، فایل‌های پیوست و دسترسی‌ها."""
import shutil
import tempfile
from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import User
from apps.core.constants import OTHER_VALUE

from .models import Announcement, Attachment, Inquiry, Judicial, Release, Samab, Visit

PDF_BYTES = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

# پوشه موقت برای جلوگیری از نوشتن فایل‌های تست در پوشه‌های واقعی سرور
TEST_MEDIA_ROOT = tempfile.mkdtemp(prefix="river-test-media-")
TEST_BACKUP_ROOT = tempfile.mkdtemp(prefix="river-test-backups-")


def tearDownModule():
    shutil.rmtree(TEST_MEDIA_ROOT, ignore_errors=True)
    shutil.rmtree(TEST_BACKUP_ROOT, ignore_errors=True)


def pdf(name="file.pdf"):
    return SimpleUploadedFile(name, PDF_BYTES, content_type="application/pdf")


@override_settings(MEDIA_ROOT=TEST_MEDIA_ROOT, BACKUP_ROOT=TEST_BACKUP_ROOT)
class BaseRecordTestCase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="manager", password="ManagerPass123", role=User.Role.MANAGER, full_name="مدیر تست"
        )
        cls.user = User.objects.create_user(
            username="expert",
            password="ExpertPass123",
            role=User.Role.USER,
            full_name="کارشناس تست",
            allowed_sections=[key for key in ["announcement", "visit", "inquiry", "samab", "judicial", "release"]],
            can_edit=True,
        )
        cls.readonly_user = User.objects.create_user(
            username="viewer",
            password="ViewerPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
            can_edit=False,
        )

    def announcement_payload(self, **overrides):
        data = {
            "violator_name": "علی محمدی",
            "date": "1403/05/12",
            "river": "کارون",
            "utm_x": "456789",
            "utm_y": "3456789",
            "region": "منطقه یک - روستای نهر",
            "violation_type": "ساخت و ساز",
            "issuer_name": "محمد رضایی",
            "archive_no": "A-100",
        }
        data.update(overrides)
        return data


class AnnouncementTests(BaseRecordTestCase):
    def test_create_announcement_and_jalali_date(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse("record_create", args=["announcement"]), self.announcement_payload())
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(record.violator_name, "علی محمدی")
        self.assertEqual(record.date, date(2024, 8, 2))
        self.assertEqual(record.created_by, self.user)
        self.assertEqual(record.river, "کارون")
        self.assertEqual(float(record.utm_x), 456789)
        self.assertEqual(float(record.utm_y), 3456789)

    def test_other_river_and_other_violation_type(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(
                river=OTHER_VALUE, river_other="شط جدید", violation_type=OTHER_VALUE, violation_type_other="برداشت شن"
            ),
        )
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(record.river, "شط جدید")
        self.assertEqual(record.violation_type, "برداشت شن")

    def test_other_river_requires_text(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(river=OTHER_VALUE, river_other=""),
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام رودخانه را وارد کنید")
        self.assertEqual(Announcement.objects.count(), 0)

    def test_numeric_validation_rejects_text(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["announcement"]), self.announcement_payload(utm_x="abc")
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "۶ رقم")
        self.assertEqual(Announcement.objects.count(), 0)

    def test_persian_digits_are_accepted(self):
        self.client.force_login(self.user)
        self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(utm_x="۴۵۶۷۸۹", utm_y="۳۴۵۶۷۸۹"),
        )
        record = Announcement.objects.get()
        self.assertEqual(float(record.utm_x), 456789)
        self.assertEqual(float(record.utm_y), 3456789)

    def test_edit_and_update_audit(self):
        self.client.force_login(self.user)
        self.client.post(reverse("record_create", args=["announcement"]), self.announcement_payload())
        record = Announcement.objects.get()
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            self.announcement_payload(violator_name="حسن کریمی", archive_no="A-101"),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.violator_name, "حسن کریمی")
        self.assertEqual(record.updated_by, self.user)
        self.assertTrue(record.updated_at >= record.created_at)

    def test_multiple_attachments_and_download(self):
        self.client.force_login(self.user)
        self.client.post(
            reverse("record_create", args=["announcement"]),
            self.announcement_payload(files=[pdf("a.pdf"), pdf("b.pdf")]),
        )
        record = Announcement.objects.get()
        self.assertEqual(record.attachments.count(), 2)
        attachment = record.attachments.first()
        self.assertTrue(attachment.file.storage.exists(attachment.file.name))

        response = self.client.get(reverse("attachment_download", args=[attachment.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment", response["Content-Disposition"])

    def test_invalid_file_type_is_rejected(self):
        self.client.force_login(self.user)
        bad = SimpleUploadedFile("malware.exe", b"MZ\x90\x00", content_type="application/octet-stream")
        response = self.client.post(
            reverse("record_create", args=["announcement"]), self.announcement_payload(files=[bad])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "مجاز نیست")
        self.assertEqual(Announcement.objects.count(), 0)

    def test_fake_extension_is_rejected(self):
        self.client.force_login(self.user)
        fake = SimpleUploadedFile("fake.pdf", b"<html>not a pdf</html>", content_type="application/pdf")
        response = self.client.post(
            reverse("record_create", args=["announcement"]), self.announcement_payload(files=[fake])
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "هم‌خوانی ندارد")

    def test_delete_requires_manager(self):
        record = Announcement.objects.create(
            violator_name="متخلف", date=date(2024, 1, 1), river="کارون", utm_x=1, utm_y=2, violation_type="ساخت و ساز"
        )
        self.client.force_login(self.user)
        response = self.client.post(reverse("record_delete", args=["announcement", record.pk]))
        self.assertEqual(response.status_code, 403)
        self.assertTrue(Announcement.objects.filter(pk=record.pk).exists())

        self.client.force_login(self.manager)
        response = self.client.post(reverse("record_delete", args=["announcement", record.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Announcement.objects.filter(pk=record.pk).exists())

    def test_list_search_with_arabic_characters(self):
        Announcement.objects.create(
            violator_name="علي رضايي", date=date(2024, 1, 1), river="کارون", utm_x=1, utm_y=2,
            violation_type="ساخت و ساز",
        )
        Announcement.objects.create(
            violator_name="حسن کریمی", date=date(2024, 1, 1), river="اروند", utm_x=1, utm_y=2,
            violation_type="کشت در بستر سیلابی",
        )
        self.client.force_login(self.user)
        response = self.client.get(reverse("record_list", args=["announcement"]), {"q": "علی"})
        self.assertContains(response, "علي رضايي")
        self.assertNotContains(response, "حسن کریمی")


class OtherSectionsTests(BaseRecordTestCase):
    def test_visit_creation(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["visit"]),
            {
                "visit_location": "پل کارون",
                "date": "1403/06/01",
                "river": "کارون",
                "inspector_name": "کارشناس احمدی",
                "driver_name": "راننده محمدی",
                "archive_no": "V-1",
            },
        )
        self.assertEqual(response.status_code, 302)
        visit = Visit.objects.get()
        self.assertEqual(visit.visit_location, "پل کارون")
        self.assertEqual(visit.date, date(2024, 8, 22))

    def test_inquiry_samir_status(self):
        self.client.force_login(self.user)
        payload = {
            "applicant_name": "شرکت آبزیان",
            "date": "1403/05/01",
            "river": "بهمنشیر",
            "region": "روستای ساحلی",
            "reference_authority": "اداره محیط زیست",
            "samir_registered": "yes",
            "registered_by": "کارشناس ثبت",
            "archive_no": "I-5",
        }
        self.client.post(reverse("record_create", args=["inquiry"]), payload)
        inquiry = Inquiry.objects.get()
        self.assertTrue(inquiry.samir_registered)
        self.assertEqual(inquiry.samir_label, "ثبت گردید")

        response = self.client.get(reverse("record_update", args=["inquiry", inquiry.pk]))
        self.assertContains(response, "ثبت گردید")

    def test_samab_requires_integer_subscription(self):
        self.client.force_login(self.user)
        payload = {
            "applicant_name": "متقاضی ساماب",
            "date": "1403/05/02",
            "river": "اروند",
            "region": "منطقه دو",
            "subscription_no": "12.5",
            "opinion_no": "N-1",
            "registered_by": "کارشناس",
            "archive_no": "S-1",
        }
        response = self.client.post(reverse("record_create", args=["samab"]), payload)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "عدد صحیح")
        self.assertEqual(Samab.objects.count(), 0)

        payload["subscription_no"] = "۱۲۳۴۵"
        self.client.post(reverse("record_create", args=["samab"]), payload)
        self.assertEqual(Samab.objects.get().subscription_no, 12345)

    def test_release_area_decimal(self):
        self.client.force_login(self.user)
        response = self.client.post(
            reverse("record_create", args=["release"]),
            {
                "violator_name": "متخلف آزادسازی",
                "date": "1403/04/10",
                "river": "کارون",
                "region": "روستای بستر",
                "violation_type": "تسطیح اراضی بستر",
                "released_area": "۱۲.۵",
                "registered_by": "کارشناس آزادسازی",
                "archive_no": "R-1",
            },
        )
        self.assertEqual(response.status_code, 302)
        release = Release.objects.get()
        self.assertEqual(float(release.released_area), 12.5)
        self.assertIn("هکتار", release.released_area_display)

    def test_judicial_with_other_violation(self):
        self.client.force_login(self.user)
        self.client.post(
            reverse("record_create", args=["judicial"]),
            {
                "violator_name": "متخلف قضایی",
                "date": "1403/03/15",
                "river": "اروند صغیر",
                "region": "روستای شرقی",
                "violation_type": OTHER_VALUE,
                "violation_type_other": "تخلیه نخاله",
                "statuses": ["ارجاع به حقوقی"],
                "archive_no": "J-9",
            },
        )
        judicial = Judicial.objects.get()
        self.assertEqual(judicial.violation_type, "تخلیه نخاله")
        self.assertEqual(judicial.statuses, "ارجاع به حقوقی")
        self.assertEqual(judicial.last_status, "ارجاع به حقوقی")


class PermissionTests(BaseRecordTestCase):
    def test_section_access_restricted(self):
        self.client.force_login(self.readonly_user)
        response = self.client.get(reverse("record_list", args=["announcement"]))
        self.assertEqual(response.status_code, 403)

        create_response = self.client.get(reverse("record_create", args=["visit"]))
        self.assertEqual(create_response.status_code, 403)

    def test_anonymous_redirected_to_login(self):
        response = self.client.get(reverse("dashboard"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

    def test_attachment_download_requires_section_access(self):
        record = Visit.objects.create(
            visit_location="محل", date=date(2024, 1, 1), river="کارون"
        )
        attachment = Attachment.objects.create(
            content_type=__import__("django.contrib.contenttypes.models", fromlist=["ContentType"]).ContentType.objects.get_for_model(Visit),
            object_id=record.pk,
            original_name="note.pdf",
            size=len(PDF_BYTES),
            file=SimpleUploadedFile("note.pdf", PDF_BYTES, content_type="application/pdf"),
        )
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("attachment_download", args=[attachment.pk])).status_code, 200)

        outsider = User.objects.create_user(
            username="outsider", password="OutsiderPass123", role=User.Role.USER, allowed_sections=["announcement"]
        )
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(reverse("attachment_download", args=[attachment.pk])).status_code, 403)
