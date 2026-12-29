"""فرم فیلترهای مشترک جستجوی پیشرفته و گزارش‌گیری."""
from __future__ import annotations

from django import forms

from apps.core.constants import VIOLATION_CHOICES, VIOLATION_NAMES
from apps.core.jalali import jalali_choices
from apps.records.forms import JalaliDateField
from apps.records.registry import SECTION_CHOICES
from apps.records.search import rivers_in_use


def _bootstrap(form):
    for field in form.fields.values():
        widget = field.widget
        css = widget.attrs.get("class", "")
        kind = " form-select" if isinstance(widget, forms.Select) else " form-control"
        widget.attrs["class"] = f"{css}{kind}".strip()
    return form


class FilterForm(forms.Form):
    """فیلترهای مشترک جستجو و گزارش."""

    section = forms.ChoiceField(
        label="بخش اطلاعاتی",
        choices=[("all", "همه بخش‌ها")] + SECTION_CHOICES,
        required=False,
    )
    q = forms.CharField(
        label="جستجوی عبارت",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "بخشی از نام، منطقه، بایگانی و ..."}),
    )
    violator = forms.CharField(label="نام متخلف", required=False)
    applicant = forms.CharField(label="نام متقاضی", required=False)
    river = forms.ChoiceField(label="رودخانه", required=False, choices=[])
    region = forms.CharField(label="منطقه – روستا", required=False)
    violation_type = forms.ChoiceField(label="نوع تخلف", required=False, choices=[])
    year = forms.ChoiceField(label="سال شمسی", required=False, choices=[])
    date_from = JalaliDateField(label="از تاریخ", required=False)
    date_to = JalaliDateField(label="تا تاریخ", required=False)
    archive_no = forms.CharField(label="شماره بایگانی", required=False)
    creator = forms.CharField(label="کاربر ثبت کننده", required=False)
    last_status = forms.CharField(label="آخرین وضعیت", required=False)
    samir = forms.ChoiceField(
        label="وضعیت ثبت سامیر",
        required=False,
        choices=[("", "همه"), ("yes", "ثبت گردید"), ("no", "ثبت نگردید")],
    )
    subscription_no = forms.CharField(
        label="شماره اشتراک",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "dir": "ltr"}),
    )
    # فیلترهای جستجوی ماژول‌های اشخاص و تصاویر
    person = forms.CharField(label="شخص انتخاب‌شده", required=False, widget=forms.HiddenInput())
    person_name = forms.CharField(
        label="نام شخص",
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "جست‌وجوی نام شخص…", "autocomplete": "off"}),
    )
    father_name = forms.CharField(label="نام پدر", required=False)
    national_id = forms.CharField(
        label="کد ملی",
        required=False,
        widget=forms.TextInput(attrs={"inputmode": "numeric", "dir": "ltr"}),
    )
    subject = forms.CharField(label="موضوع تصاویر", required=False)
    description = forms.CharField(label="عبارت در توضیحات کلی مجموعه", required=False)
    photo_description = forms.CharField(label="عبارت در توضیحات اختصاصی تصاویر", required=False)
    has_records = forms.ChoiceField(
        label="وضعیت سوابق شخص",
        required=False,
        choices=[("", "همه"), ("yes", "دارای سابقه"), ("no", "بدون سابقه")],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        rivers = rivers_in_use()
        self.fields["river"].choices = [("", "همه رودخانه‌ها")] + [(r, r) for r in rivers]
        violations = list(VIOLATION_NAMES)
        from apps.records.forms import existing_values

        for value in existing_values("violation_type"):
            if value not in violations:
                violations.append(value)
        self.fields["violation_type"].choices = [("", "همه انواع تخلف")] + [(v, v) for v in violations]
        self.fields["year"].choices = [("", "همه سال‌ها")] + [(str(y), label) for y, label in jalali_choices()]
        self.fields["section"].required = False
        from django.urls import reverse

        self.fields["person"].widget.attrs["id"] = "id_person"
        self.fields["person_name"].widget.attrs.update(
            {
                "data-person-autocomplete": "1",
                "data-person-search-url": reverse("person_search"),
                "data-person-hidden": "id_person",
                "data-person-no-create": "1",
            }
        )
        _bootstrap(self)

    def clean_year(self):
        value = self.cleaned_data.get("year")
        return value or ""


class ReportForm(FilterForm):
    """همان فیلترها برای گزارش‌گیری."""


class BackupUploadForm(forms.Form):
    backup_file = forms.FileField(
        label="فایل نسخه پشتیبان (ZIP)",
        widget=forms.ClearableFileInput(attrs={"accept": ".zip", "class": "form-control"}),
        error_messages={"required": "انتخاب فایل نسخه پشتیبان الزامی است."},
    )

    def clean_backup_file(self):
        uploaded = self.cleaned_data["backup_file"]
        if not uploaded.name.lower().endswith(".zip"):
            raise forms.ValidationError("فقط فایل ZIP تهیه‌شده توسط همین سامانه قابل بازیابی است.")
        if uploaded.size > 500 * 1024 * 1024:
            raise forms.ValidationError("حجم فایل پشتیبان بیش از ۵۰۰ مگابایت است.")
        return uploaded
