"""تست‌های ارتقای ماژول اشخاص: Autocomplete، نام پدر، کد ملی و حفظ سوابق."""
from __future__ import annotations

from datetime import date
from pathlib import Path

from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import User

from .models import Announcement, Inquiry, Person
from .persons import merge_persons, normalize_person_name, validate_national_id


def make_national_id(first9: str) -> str:
    digits = str(first9).zfill(9)
    total = sum(int(digits[i]) * (10 - i) for i in range(9))
    remainder = total % 11
    check = remainder if remainder < 2 else 11 - remainder
    return digits + str(check)


def to_persian_digits(value: str) -> str:
    table = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")
    return str(value).translate(table)


VALID_NID_1 = make_national_id("123456789")
VALID_NID_2 = make_national_id("987654321")
VALID_NID_LEADING_ZERO = make_national_id("001234567")


def announcement_payload(**overrides):
    data = {
        "violator_name": "علی محمدی",
        "date": "1403/05/12",
        "river": "کارون",
        "utm_x": "456789",
        "utm_y": "3456789",
        "region": "منطقه یک",
        "violation_type": "ساخت و ساز",
        "issuer_name": "صادرکننده",
        "archive_no": "A-1",
    }
    data.update(overrides)
    return data


class PersonUpgradeBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="upgrade_manager",
            password="ManagerPass123",
            role=User.Role.MANAGER,
            full_name="مدیر",
        )
        cls.user = User.objects.create_user(
            username="upgrade_user",
            password="UserPass123",
            role=User.Role.USER,
            full_name="کاربر",
            allowed_sections=[
                "announcement", "inquiry", "samab", "judicial", "release", "images", "persons",
            ],
            can_edit=True,
        )
        cls.viewer = User.objects.create_user(
            username="upgrade_viewer",
            password="ViewerPass123",
            role=User.Role.USER,
            allowed_sections=["persons"],
            can_edit=False,
        )
        cls.outsider = User.objects.create_user(
            username="upgrade_outsider",
            password="OutsiderPass123",
            role=User.Role.USER,
            allowed_sections=["visit"],
        )


class PersonSearchTests(PersonUpgradeBase):
    def setUp(self):
        self.client.force_login(self.user)

    def search(self, query):
        return self.client.get(reverse("person_search"), {"q": query})

    def test_search_by_three_letter_prefix(self):
        Person.objects.create(full_name="علی محمدی")
        Person.objects.create(full_name="حسن کریمی")
        response = self.search("علی")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertTrue(data["ok"])
        self.assertEqual([item["full_name"] for item in data["results"]], ["علی محمدی"])

    def test_search_by_middle_part_of_name(self):
        Person.objects.create(full_name="علی محمدی")
        response = self.search("محمد")
        self.assertEqual([item["full_name"] for item in response.json()["results"]], ["علی محمدی"])

    def test_search_requires_minimum_three_characters(self):
        Person.objects.create(full_name="علی محمدی")
        response = self.search("عل")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])

    def test_arabic_persian_and_half_space_normalization(self):
        Person.objects.create(full_name="علی\u200cمحمدی")
        for query in ["علي محمدي", "علی  محمدی", "علي\u200cمحمدي"]:
            response = self.search(query)
            self.assertEqual(
                [item["full_name"] for item in response.json()["results"]], ["علی\u200cمحمدی"]
            )
        self.assertEqual(normalize_person_name("علي محمدي"), normalize_person_name("علی محمدی"))

    def test_old_person_without_father_or_national_id_is_selectable(self):
        person = Person.objects.create(full_name="علی محمدی")
        response = self.search("علی محمدی")
        results = response.json()["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["id"], person.pk)
        self.assertEqual(results[0]["father_name"], "")
        self.assertEqual(results[0]["national_id_masked"], "")
        self.assertEqual(response.json()["message"], "")

    def test_result_shows_father_name_and_masked_national_id(self):
        Person.objects.create(
            full_name="علی محمدی",
            father_name="حسن",
            national_id=VALID_NID_1,
        )
        item = self.search("علی").json()["results"][0]
        self.assertEqual(item["full_name"], "علی محمدی")
        self.assertEqual(item["father_name"], "حسن")
        self.assertTrue(item["national_id_masked"].startswith("******"))
        self.assertEqual(item["national_id_masked"], "******" + to_persian_digits(VALID_NID_1[-4:]))
        self.assertNotIn(VALID_NID_1, response_text(item))

    def test_father_name_and_national_id_are_not_search_criteria(self):
        Person.objects.create(full_name="علی محمدی", father_name="حسن", national_id=VALID_NID_1)
        self.assertEqual(self.search("حسن").json()["results"], [])
        self.assertEqual(self.search(VALID_NID_1).json()["results"], [])

    def test_results_are_unique_and_limited_to_ten(self):
        Person.objects.create(full_name="علی محمدی")
        Person.objects.create(full_name="علی محمدی")  # شخص هم‌نام مجاز در سامانه
        for index in range(25):
            Person.objects.create(full_name=f"علی شخص {index}")
        response = self.search("علی")
        results = response.json()["results"]
        self.assertLessEqual(len(results), 10)
        names = [item["full_name"] for item in results]
        self.assertEqual(len(names), len(set(names)))
        self.assertGreaterEqual(len(results), 10)

    def test_search_permission_control(self):
        Person.objects.create(full_name="علی محمدی")
        self.client.logout()
        response = self.search("علی")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login/", response["Location"])

        self.client.force_login(self.outsider)
        self.assertEqual(self.search("علی").status_code, 403)

        self.client.force_login(self.viewer)
        response = self.search("علی")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()["results"]), 1)

    def test_autocomplete_script_guards_against_stale_results(self):
        script = (
            Path(__file__).resolve().parent.parent.parent
            / "static" / "js" / "person_autocomplete.js"
        ).read_text(encoding="utf-8")
        self.assertIn("AbortController", script)
        self.assertIn("reqId !== state.seq", script)
        self.assertIn("DEBOUNCE_MS", script)
        self.assertIn("ArrowDown", script)
        self.assertIn("شخصی با این نام پیدا نشد", script)
        self.assertIn("ثبت شخص جدید", script)
        self.assertIn("person-ac-warning", script)


def response_text(item: dict) -> str:
    return " ".join(str(value) for value in item.values())


class RecordFormAutocompleteTests(PersonUpgradeBase):
    def setUp(self):
        self.client.force_login(self.user)

    def test_form_has_single_name_field_with_autocomplete_and_hidden_person(self):
        response = self.client.get(reverse("record_create", args=["announcement"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-person-autocomplete")
        self.assertContains(response, reverse("person_search"))
        self.assertContains(response, 'name="person"')
        self.assertContains(response, 'type="hidden"')
        self.assertContains(response, "person_autocomplete.js")
        self.assertNotContains(response, "شخص (انتخاب از فهرست اشخاص)")
        html = response.content.decode("utf-8")
        self.assertNotIn('<select name="person"', html)

    def test_search_all_persons_not_embedded_in_form_html(self):
        for index in range(15):
            Person.objects.create(full_name=f"شخص محرمانه {index}")
        response = self.client.get(reverse("record_create", args=["announcement"]))
        html = response.content.decode("utf-8")
        for index in range(15):
            self.assertNotIn(f"شخص محرمانه {index}", html)

    def test_typing_name_alone_does_not_create_person(self):
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            announcement_payload(violator_name="شخص کاملاً جدید"),
        )
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(record.violator_name, "شخص کاملاً جدید")
        self.assertIsNone(record.person_id)
        self.assertEqual(Person.objects.count(), 0)

    def test_explicit_new_person_creation_links_record(self):
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            announcement_payload(violator_name="شخص جدید صریح", person_create="1"),
        )
        self.assertEqual(response.status_code, 302)
        person = Person.objects.get()
        record = Announcement.objects.get()
        self.assertEqual(person.full_name, "شخص جدید صریح")
        self.assertEqual(record.person_id, person.pk)

    def test_new_person_with_existing_name_reuses_person(self):
        existing = Person.objects.create(full_name="علی محمدی", father_name="حسن")
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            announcement_payload(violator_name="علي محمدي", person_create="1"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Person.objects.count(), 1)
        record = Announcement.objects.get()
        self.assertEqual(record.person_id, existing.pk)

    def test_selecting_existing_person_sets_name_and_link(self):
        person = Person.objects.create(full_name="علی محمدی")
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            announcement_payload(violator_name="متن دلخواه", person=str(person.pk), person_selected="1"),
        )
        self.assertEqual(response.status_code, 302)
        record = Announcement.objects.get()
        self.assertEqual(record.violator_name, "علی محمدی")
        self.assertEqual(record.person_id, person.pk)

    def test_old_person_without_extra_fields_can_be_selected(self):
        person = Person.objects.create(full_name="شخص قدیمی")
        response = self.client.post(
            reverse("record_create", args=["announcement"]),
            announcement_payload(violator_name="شخص قدیمی", person=str(person.pk), person_selected="1"),
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Announcement.objects.get().person_id, person.pk)

    def test_edit_form_shows_linked_person_and_keeps_id(self):
        person = Person.objects.create(full_name="علی محمدی", father_name="حسن")
        record = Announcement.objects.create(
            violator_name="علی محمدی",
            date=date(2024, 1, 1),
            river="کارون",
            violation_type="ساخت و ساز",
        )
        self.assertEqual(record.person_id, person.pk)
        response = self.client.get(reverse("record_update", args=["announcement", record.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "data-person-autocomplete")
        self.assertContains(response, f'value="{person.pk}"')
        self.assertContains(response, "علی محمدی")

        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            announcement_payload(violator_name="علی محمدی"),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.person_id, person.pk)
        self.assertEqual(record.violator_name, "علی محمدی")

    def test_edit_does_not_rewrite_different_text_without_explicit_choice(self):
        person = Person.objects.create(full_name="علی محمدی")
        record = Announcement.objects.create(
            violator_name="علی محمدی",
            date=date(2024, 1, 1),
            river="کارون",
            violation_type="ساخت و ساز",
        )
        Announcement.objects.filter(pk=record.pk).update(violator_name="علی قدیمی")
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            announcement_payload(violator_name="علی قدیمی", person=str(person.pk)),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.violator_name, "علی قدیمی")
        self.assertEqual(record.person_id, person.pk)

    def test_edit_can_change_linked_person_from_suggestions(self):
        person_a = Person.objects.create(full_name="علی محمدی")
        person_b = Person.objects.create(full_name="حسن کریمی")
        record = Announcement.objects.create(
            violator_name="علی محمدی",
            date=date(2024, 1, 1),
            river="کارون",
            violation_type="ساخت و ساز",
        )
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            announcement_payload(violator_name="حسن کریمی", person=str(person_b.pk), person_selected="1"),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.person_id, person_b.pk)
        self.assertEqual(record.violator_name, "حسن کریمی")

    def test_edit_can_create_and_link_new_person(self):
        record = Announcement.objects.create(
            violator_name="علی محمدی",
            date=date(2024, 1, 1),
            river="کارون",
            violation_type="ساخت و ساز",
        )
        response = self.client.post(
            reverse("record_update", args=["announcement", record.pk]),
            announcement_payload(violator_name="شخص تازه", person_create="1"),
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        person = Person.objects.get(full_name="شخص تازه")
        self.assertEqual(record.person_id, person.pk)
        self.assertEqual(record.violator_name, "شخص تازه")

    def test_autocomplete_enabled_on_all_person_sections(self):
        for section in ["announcement", "inquiry", "samab", "judicial", "release"]:
            response = self.client.get(reverse("record_create", args=[section]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, "data-person-autocomplete")

    def test_edit_keeps_existing_links_for_all_sections(self):
        person = Person.objects.create(full_name="شخص مشترک")
        Announcement.objects.create(
            violator_name="شخص مشترک", date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        Inquiry.objects.create(
            applicant_name="شخص مشترک", date=date(2024, 1, 2), river="کارون"
        )
        self.assertEqual(Announcement.objects.get().person_id, person.pk)
        self.assertEqual(Inquiry.objects.get().person_id, person.pk)

    def test_edit_inquiry_update_with_linked_person(self):
        person = Person.objects.create(full_name="شرکت آبزیان")
        record = Inquiry.objects.create(
            applicant_name="شرکت آبزیان",
            date=date(2024, 1, 1),
            river="کارون",
            samir_registered=True,
        )
        response = self.client.post(
            reverse("record_update", args=["inquiry", record.pk]),
            {
                "applicant_name": "شرکت آبزیان",
                "person": str(person.pk),
                "date": "1403/05/12",
                "river": "کارون",
                "region": "",
                "reference_authority": "",
                "samir_registered": "yes",
                "registered_by": "",
                "archive_no": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.person_id, person.pk)


class PersonExtraFieldsTests(PersonUpgradeBase):
    def setUp(self):
        self.client.force_login(self.user)

    def test_create_person_without_father_and_national_id(self):
        response = self.client.post(reverse("person_create"), {"full_name": "شخص بدون اطلاعات"})
        self.assertEqual(response.status_code, 302)
        person = Person.objects.get(full_name="شخص بدون اطلاعات")
        self.assertEqual(person.father_name, "")
        self.assertIsNone(person.national_id)

    def test_create_and_edit_person_with_father_name(self):
        response = self.client.post(
            reverse("person_create"), {"full_name": "علی محمدی", "father_name": "حسن"}
        )
        self.assertEqual(response.status_code, 302)
        person = Person.objects.get()
        self.assertEqual(person.father_name, "حسن")

        response = self.client.post(
            reverse("person_update", args=[person.pk]),
            {"full_name": "علی محمدی", "father_name": "رضا", "national_id": ""},
        )
        self.assertEqual(response.status_code, 302)
        person.refresh_from_db()
        self.assertEqual(person.father_name, "رضا")
        self.assertIsNone(person.national_id)

    def test_create_person_with_valid_national_id_and_persian_digits(self):
        response = self.client.post(
            reverse("person_create"),
            {
                "full_name": "علی محمدی",
                "father_name": "",
                "national_id": to_persian_digits(VALID_NID_LEADING_ZERO),
            },
        )
        self.assertEqual(response.status_code, 302)
        person = Person.objects.get()
        self.assertEqual(person.national_id, VALID_NID_LEADING_ZERO)
        self.assertTrue(person.national_id.startswith("0"))

    def test_arabic_digits_national_id_is_normalized(self):
        arabic = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
        response = self.client.post(
            reverse("person_create"),
            {"full_name": "شخص عربی", "national_id": VALID_NID_1.translate(arabic)},
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Person.objects.get().national_id, VALID_NID_1)

    def test_invalid_national_id_is_rejected(self):
        bad = VALID_NID_1[:-1] + str((int(VALID_NID_1[-1]) + 1) % 10)
        response = self.client.post(
            reverse("person_create"), {"full_name": "شخص نامعتبر", "national_id": bad}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کد ملی وارد شده معتبر نیست")
        self.assertEqual(Person.objects.count(), 0)

        response = self.client.post(
            reverse("person_create"), {"full_name": "شخص نامعتبر", "national_id": "12345"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "۱۰ رقم")
        self.assertEqual(Person.objects.count(), 0)

        response = self.client.post(
            reverse("person_create"), {"full_name": "شخص نامعتبر", "national_id": "1111111111"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Person.objects.count(), 0)

    def test_duplicate_national_id_is_rejected(self):
        Person.objects.create(full_name="شخص اول", national_id=VALID_NID_1)
        response = self.client.post(
            reverse("person_create"), {"full_name": "شخص دوم", "national_id": VALID_NID_1}
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "کد ملی برای شخص دیگری ثبت شده است")
        self.assertEqual(Person.objects.count(), 1)

    def test_person_can_be_edited_with_own_national_id(self):
        person = Person.objects.create(full_name="شخص اول", national_id=VALID_NID_1)
        response = self.client.post(
            reverse("person_update", args=[person.pk]),
            {"full_name": "شخص اول", "father_name": "پدر", "national_id": VALID_NID_1},
        )
        self.assertEqual(response.status_code, 302)
        person.refresh_from_db()
        self.assertEqual(person.national_id, VALID_NID_1)
        self.assertEqual(person.father_name, "پدر")

    def test_person_detail_shows_father_and_national_id_or_empty_mark(self):
        empty = Person.objects.create(full_name="بدون اطلاعات")
        response = self.client.get(reverse("persons_detail", args=[empty.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام پدر")
        self.assertContains(response, "کد ملی")
        self.assertContains(response, "—")

        filled = Person.objects.create(
            full_name="علی محمدی", father_name="حسن", national_id=VALID_NID_1
        )
        response = self.client.get(reverse("persons_detail", args=[filled.pk]))
        self.assertContains(response, "حسن")
        self.assertContains(response, to_persian_digits(VALID_NID_1))

    def test_person_form_shows_new_fields(self):
        response = self.client.get(reverse("person_create"))
        self.assertContains(response, 'name="father_name"')
        self.assertContains(response, 'name="national_id"')
        self.assertContains(response, "نام پدر")
        self.assertContains(response, "کد ملی")

    def test_person_edit_name_keeps_id_and_records(self):
        person = Person.objects.create(full_name="علی محمدی")
        Announcement.objects.create(
            violator_name="علی محمدی", date=date(2024, 1, 1), river="کارون", violation_type="ساخت و ساز"
        )
        old_pk = person.pk
        response = self.client.post(
            reverse("person_update", args=[person.pk]),
            {"full_name": "علی محمدی اصل", "father_name": "", "national_id": ""},
        )
        self.assertEqual(response.status_code, 302)
        person.refresh_from_db()
        self.assertEqual(person.pk, old_pk)
        self.assertEqual(Announcement.objects.get().person_id, old_pk)

    def test_merge_transfers_father_name_and_national_id(self):
        source = Person.objects.create(
            full_name="علی محمودی", father_name="حسن", national_id=VALID_NID_1
        )
        target = Person.objects.create(full_name="علی محمدی")
        moved = merge_persons(source, target)
        target.refresh_from_db()
        self.assertTrue(moved["father_name_transferred"])
        self.assertTrue(moved["national_id_transferred"])
        self.assertEqual(target.father_name, "حسن")
        self.assertEqual(target.national_id, VALID_NID_1)
        self.assertFalse(Person.objects.filter(pk=source.pk).exists())

    def test_merge_does_not_overwrite_conflicting_national_id(self):
        source = Person.objects.create(full_name="علی محمودی", national_id=VALID_NID_2)
        target = Person.objects.create(full_name="علی محمدی", national_id=VALID_NID_1, father_name="پدر مقصد")
        moved = merge_persons(source, target)
        target.refresh_from_db()
        self.assertTrue(moved["national_id_conflict"])
        self.assertEqual(target.national_id, VALID_NID_1)
        self.assertEqual(target.father_name, "پدر مقصد")
        self.assertFalse(Person.objects.filter(pk=source.pk).exists())

    def test_merge_keeps_existing_target_father_name(self):
        source = Person.objects.create(full_name="علی محمودی", father_name="پدر مبدأ")
        target = Person.objects.create(full_name="علی محمدی", father_name="پدر مقصد")
        moved = merge_persons(source, target)
        target.refresh_from_db()
        self.assertFalse(moved["father_name_transferred"])
        self.assertEqual(target.father_name, "پدر مقصد")

    def test_validation_helper(self):
        self.assertEqual(validate_national_id(VALID_NID_1), VALID_NID_1)
        self.assertEqual(validate_national_id(to_persian_digits(VALID_NID_1)), VALID_NID_1)
        self.assertIsNone(validate_national_id(""))
        with self.assertRaises(ValueError):
            validate_national_id("123")
