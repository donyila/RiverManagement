"""فرم‌های ثبت و ویرایش شش بخش اطلاعاتی با اعتبارسنجی فارسی."""
from __future__ import annotations

import re
from decimal import Decimal

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse

from apps.core.constants import (
    JUDICIAL_OTHER_LABEL,
    JUDICIAL_STATUS_CHOICES,
    JUDICIAL_STATUS_LABELS,
    OTHER_VALUE,
    RIVER_CHOICES,
    RIVER_FORM_CHOICES,
    VIOLATION_CHOICES,
    VIOLATION_FORM_CHOICES,
    VIOLATION_NAMES,
)
from apps.core.jalali import normalize_digits, normalize_persian_text, to_jalali, to_persian_digits

from . import models
from .attachments import validate_upload


# --------------------------------------------------------------- کنترل تاریخ
class JalaliDateInput(forms.TextInput):
    def __init__(self, attrs=None):
        base = {
            "class": "form-control jalali-date",
            "data-jalali": "1",
            "autocomplete": "off",
            "placeholder": "۱۴۰۳/۰۵/۱۲",
            "dir": "ltr",
            "inputmode": "numeric",
        }
        if attrs:
            base.update(attrs)
        super().__init__(base)


class JalaliDateField(forms.Field):
    """فیلد تاریخ که ورودی شمسی می‌گیرد و تاریخ میلادی ذخیره می‌کند."""

    widget = JalaliDateInput
    default_error_messages = {"invalid": "تاریخ وارد شده معتبر نیست."}

    def to_python(self, value):
        if value in self.empty_values:
            return None
        return normalize_digits(value)

    def clean(self, value):
        value = self.to_python(value)
        if value in self.empty_values:
            return None
        from apps.core.jalali import parse_jalali

        return parse_jalali(value, self.label or "تاریخ")


# ------------------------------------------------------ مختصات UTM (عدد صحیح)
class UTMDigitsField(forms.Field):
    """مختصات UTM: عدد صحیح با تعداد ارقام ثابت و بدون اعشار یا جداکننده."""

    def __init__(self, digits: int, example: str = "", **kwargs):
        self.digits = digits
        self.example = example
        kwargs.setdefault(
            "widget",
            forms.TextInput(attrs={"inputmode": "numeric", "dir": "ltr", "data-numeric": "integer"}),
        )
        super().__init__(**kwargs)
        label = self.label or "مختصات"
        self.error_messages = {
            "required": f"وارد کردن {label} الزامی است.",
            "invalid": (
                f"{label} باید دقیقاً {to_persian_digits(str(digits))} رقم و فقط عدد صحیح باشد "
                "(بدون اعشار، نقطه، ویرگول، فاصله یا علامت منفی)."
                + (f" مثال: {example}" if example else "")
            ),
        }

    def prepare_value(self, value):
        if value in self.empty_values:
            return ""
        return models.utm_text(value, self.digits)

    def to_python(self, value):
        if value in self.empty_values:
            return ""
        return normalize_digits(str(value)).strip()

    def clean(self, value):
        value = self.to_python(value)
        if value == "":
            if self.required:
                raise ValidationError(self.error_messages["required"], code="required")
            return None
        if not re.fullmatch(r"\d{%d}" % self.digits, value):
            raise ValidationError(self.error_messages["invalid"], code="invalid")
        return Decimal(value)


# ------------------------------------------------------------- فیلد چند فایلی
class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """پذیرش یک یا چند فایل در یک ورودی."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleFileInput())
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        if isinstance(data, (list, tuple)):
            return [super(MultipleFileField, self).clean(item, initial) for item in data if item]
        if data in self.empty_values:
            return []
        return [super().clean(data, initial)]


# --------------------------------------------------------------------- ابزارها
def existing_values(field: str) -> list[str]:
    """مقادیر سفارشی ثبت‌شده در پایگاه داده برای فهرست‌های کشویی."""
    values: set[str] = set()
    model_fields = {
        "river": (models.Announcement, models.Visit, models.Inquiry, models.Samab, models.Judicial, models.Release),
        "violation_type": (models.Announcement, models.Judicial, models.Release),
    }
    for model in model_fields.get(field, ()):
        values.update(
            model.objects.exclude(**{field: ""}).values_list(field, flat=True).distinct()[:200]
        )
    return sorted(values)


def choices_with_custom(base_choices, field: str):
    names = [value for value, _ in base_choices]
    for value in existing_values(field):
        if value not in names:
            names.append(value)
    return [(value, value) for value in names] + [(OTHER_VALUE, "سایر")]


class BaseRecordForm(forms.ModelForm):
    """فرم پایه مشترک: تاریخ شمسی، رودخانه با گزینه سایر و فایل‌های پیوست."""

    # نام فیلد شخص در مدل؛ در فرم‌هایی که شخص ندارند (مثل بازدید) None است
    PERSON_NAME_FIELD: str | None = None

    date = JalaliDateField(label="تاریخ")
    river = forms.ChoiceField(label="رودخانه", choices=RIVER_FORM_CHOICES)
    river_other = forms.CharField(
        label="نام رودخانه (سایر)",
        required=False,
        max_length=120,
        widget=forms.TextInput(
            attrs={"placeholder": "نام رودخانه را وارد کنید", "data-other-input": "river"}
        ),
    )
    files = MultipleFileField(
        label="فایل پیوست",
        required=False,
        widget=MultipleFileInput(attrs={"multiple": True}),
        help_text="می‌توانید چند فایل انتخاب کنید. فرمت‌های مجاز: PDF، DOC، DOCX، XLS، XLSX، JPG، JPEG، PNG",
    )
    remove_attachments = forms.MultipleChoiceField(
        label="حذف فایل‌های موجود",
        required=False,
        widget=forms.CheckboxSelectMultiple,
        choices=(),
    )

    OTHER_PAIRS = {"river": "river_other", "violation_type": "violation_type_other"}

    NUMERIC_FIELDS = (
        "subscription_no",
        "released_area",
        "total_area",
        "flood_plain_area",
        "quantitative_buffer_area",
        "qualitative_buffer_area",
        "outside_buffer_area",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._normalize_numeric_fields()
        self.fields["river"].choices = choices_with_custom(RIVER_CHOICES, "river")
        if "violation_type" in self.fields:
            self.fields["violation_type"].choices = choices_with_custom(VIOLATION_CHOICES, "violation_type")

        instance = self.instance
        if instance and instance.pk:
            if instance.date:
                self.initial["date"] = to_jalali(instance.date).strftime("%Y/%m/%d")
            river = (instance.river or "").strip()
            standard_rivers = [value for value, _ in RIVER_CHOICES]
            if river and river not in standard_rivers:
                self.initial["river"] = OTHER_VALUE
                self.initial["river_other"] = river
            violation = getattr(instance, "violation_type", "") or ""
            if violation and violation not in VIOLATION_NAMES:
                self.initial["violation_type"] = OTHER_VALUE
                self.initial["violation_type_other"] = violation
            self.fields["remove_attachments"].choices = [
                (str(att.pk), att.original_name) for att in instance.attachments.all()
            ]

        self._setup_person_field()
        self._apply_bootstrap()

    def _setup_person_field(self):
        """تبدیل فیلد نام به ورودی یکپارچه با جست‌وجوی خودکار اشخاص.

        فیلد مستقل «شخص» از رابط کاربری حذف می‌شود و فقط شناسه Person در یک
        فیلد مخفی نگه داشته می‌شود. فیلدهای مخفی person_create و person_selected
        تصمیم صریح کاربر (ثبت شخص جدید یا انتخاب از پیشنهادها) را منتقل می‌کنند.
        """
        name_field = self.PERSON_NAME_FIELD
        if not name_field:
            return
        from .models import Person

        person_field = forms.ModelChoiceField(
            queryset=Person.objects.all(),
            required=False,
            label="شناسه شخص",
            widget=forms.HiddenInput(attrs={"data-person-id": "1"}),
        )
        if self.instance and self.instance.pk and getattr(self.instance, "person_id", None):
            person_field.initial = self.instance.person_id
        self.fields["person"] = person_field
        self.fields["person_create"] = forms.BooleanField(
            required=False, widget=forms.HiddenInput(attrs={"data-person-create": "1"})
        )
        self.fields["person_selected"] = forms.BooleanField(
            required=False, widget=forms.HiddenInput(attrs={"data-person-selected": "1"})
        )
        name = self.fields[name_field]
        name.required = False
        attrs = name.widget.attrs
        attrs.update(
            {
                "autocomplete": "off",
                "data-person-autocomplete": "1",
                "data-person-search-url": reverse("person_search"),
                "data-person-hidden": "id_person",
                "data-person-create-input": "id_person_create",
                "data-person-selected-input": "id_person_selected",
                "aria-autocomplete": "list",
                "aria-expanded": "false",
                "role": "combobox",
            }
        )
        if self.instance and self.instance.pk and getattr(self.instance, "person_id", None):
            attrs["data-person-initial-name"] = self.instance.person.full_name
            attrs["data-person-initial-id"] = str(self.instance.person_id)

    def _normalize_numeric_fields(self):
        """تبدیل ارقام فارسی و جداکننده‌ها پیش از اعتبارسنجی فیلدهای عددی."""
        for name in self.NUMERIC_FIELDS:
            if name not in self.fields:
                continue
            field = self.fields[name]
            original_clean = field.clean

            def clean(value, _original=original_clean, _field=field):
                if isinstance(value, str):
                    value = (
                        normalize_digits(value)
                        .replace("٬", ",")
                        .replace("٫", ".")
                        .strip()
                    )
                    invalid_message = _field.error_messages.get("invalid", "عدد وارد شده معتبر نیست.")
                    # جداکننده هزارگان فقط با گروه‌بندی درست پذیرفته می‌شود؛
                    # مثلاً «12,5» خطاست و نباید بی‌صدا به ۱۲۵ تبدیل شود.
                    if "," in value:
                        if not re.fullmatch(r"[+-]?\d{1,3}(?:,\d{3})+(?:\.\d*)?", value):
                            raise ValidationError(invalid_message)
                        value = value.replace(",", "")
                    # فقط عدد اعشاری معمول پذیرفته می‌شود (نه نماد علمی مانند 1e5)
                    if value and not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", value):
                        raise ValidationError(invalid_message)
                return _original(value)

            field.clean = clean

    # ---------------------------------------------------------------- ظاهر
    def _apply_bootstrap(self):
        for name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = "form-check-input"
                continue
            if isinstance(widget, forms.CheckboxSelectMultiple):
                continue
            if isinstance(widget, forms.HiddenInput):
                continue
            css = widget.attrs.get("class", "")
            kind = " form-select" if isinstance(widget, forms.Select) else " form-control"
            if kind.strip() not in css:
                widget.attrs["class"] = f"{css}{kind}".strip()
            if field.required and not isinstance(widget, forms.HiddenInput):
                widget.attrs["required"] = "required"
            if field.help_text:
                widget.attrs.setdefault("aria-describedby", f"help_{name}")

    # ------------------------------------------------------------ اعتبارسنجی
    def clean(self):
        cleaned = super().clean()
        for field_name, other_name in self.OTHER_PAIRS.items():
            if field_name not in self.fields:
                continue
            value = (cleaned.get(field_name) or "").strip()
            if value == OTHER_VALUE:
                custom = normalize_persian_text(cleaned.get(other_name) or "")
                if not custom:
                    message = (
                        "نام رودخانه را وارد کنید." if field_name == "river" else "نوع تخلف را وارد کنید."
                    )
                    self.add_error(other_name, message)
                else:
                    cleaned[field_name] = custom
            elif value:
                cleaned[field_name] = normalize_persian_text(value)
        name_field = self.PERSON_NAME_FIELD
        if name_field:
            self._resolve_person_choice(cleaned, name_field)
        return cleaned

    def _resolve_person_choice(self, cleaned, name_field):
        """تعیین شخص مرتبط با رکورد بدون تغییر خودکار نام یا ساخت خودکار شخص."""
        from .persons import find_person_by_name

        person = cleaned.get("person")
        # متن نمایشی نام دست‌نخورده می‌ماند؛ یکسان‌سازی فقط برای مقایسه و اتصال است
        typed_name = (cleaned.get(name_field) or "").strip()
        create_new = bool(cleaned.get("person_create"))
        selected = bool(cleaned.get("person_selected"))
        instance = self.instance
        is_edit = bool(instance and instance.pk)
        instance_person = instance.person if (is_edit and getattr(instance, "person_id", None)) else None
        self._resolved_person = None
        self._new_person_name = ""

        if selected and person is not None:
            # انتخاب صریح از پیشنهادها: نام نمایشی با نام پرونده شخص هم‌خوان می‌شود
            cleaned[name_field] = person.full_name
            self._resolved_person = person
            return

        if create_new and typed_name:
            # ثبت شخص جدید فقط با اقدام صریح کاربر و در تراکنش ذخیره فرم
            existing = find_person_by_name(typed_name)
            if existing is not None:
                # نام دقیقاً یکسان از قبل وجود دارد؛ از تکرار جلوگیری می‌شود
                self._resolved_person = existing
            else:
                self._new_person_name = typed_name
            cleaned[name_field] = typed_name
            return

        if person is not None:
            self._resolved_person = person
            if not typed_name:
                cleaned[name_field] = person.full_name
            elif not is_edit:
                cleaned[name_field] = person.full_name
            else:
                # در ویرایش، اگر نام متنی با نام شخص تفاوت دارد بدون تصمیم صریح بازنویسی نمی‌شود
                cleaned[name_field] = typed_name
            return

        if not typed_name:
            if instance_person is not None:
                self._resolved_person = instance_person
                cleaned[name_field] = instance_person.full_name
                return
            self.add_error(name_field, "این فیلد الزامی است.")
            return

        cleaned[name_field] = typed_name
        exact = find_person_by_name(typed_name)
        if exact is not None:
            self._resolved_person = exact
        elif instance_person is not None:
            # ویرایش رکورد متصل: ارتباط قبلی بدون تصمیم صریح حفظ می‌شود
            self._resolved_person = instance_person

    def clean_files(self):
        files = self.cleaned_data.get("files") or []
        errors = []
        for uploaded in files:
            try:
                validate_upload(uploaded)
            except ValidationError as exc:
                errors.extend(exc.messages)
        if errors:
            raise ValidationError(errors)
        return files

    # ------------------------------------------------------------- ذخیره‌سازی
    def save(self, commit=True):
        record = super().save(commit=False)
        if not record.pk:
            user = getattr(self, "current_user", None)
            record.created_by = user
        record.updated_by = getattr(self, "current_user", None)
        new_name = ""
        if self.PERSON_NAME_FIELD:
            # تصمیم شخص در فرم نهایی شده است؛ اتصال خودکار بر اساس متن نام انجام نشود
            record._person_locked = True
            person = getattr(self, "_resolved_person", None)
            new_name = getattr(self, "_new_person_name", "")
            if new_name:
                record.person = None
            elif person is not None:
                record.person = person
            else:
                record.person = None
        if commit:
            # ساخت شخص جدید و ذخیره رکورد در یک تراکنش امن
            with transaction.atomic():
                if new_name:
                    from .persons import resolve_person

                    record.person = resolve_person(new_name)
                record.save()
        return record


class SamirChoiceField(forms.TypedChoiceField):
    """فهرست دو گزینه‌ای ثبت سامیر با نمایش صحیح مقدار ذخیره‌شده."""

    def prepare_value(self, value):
        if isinstance(value, bool):
            return "yes" if value else "no"
        return super().prepare_value(value)


class ViolationFieldMixin(forms.Form):
    """افزودن فیلد نوع تخلف با گزینه سایر به فرم‌های مرتبط."""

    violation_type = forms.ChoiceField(label="نوع تخلف", choices=VIOLATION_FORM_CHOICES)
    violation_type_other = forms.CharField(
        label="نوع تخلف (سایر)",
        required=False,
        max_length=150,
        widget=forms.TextInput(
            attrs={"placeholder": "نوع تخلف را وارد کنید", "data-other-input": "violation_type"}
        ),
    )


# ------------------------------------------------------------------- اخطاریه‌ها
class AnnouncementForm(BaseRecordForm):
    PERSON_NAME_FIELD = "violator_name"

    class Meta:
        model = models.Announcement
        fields = [
            "violator_name",
            "date",
            "river",
            "utm_x",
            "utm_y",
            "region",
            "violation_type",
            "issuer_name",
            "archive_no",
        ]
        widgets = {
            "violator_name": forms.TextInput(attrs={"placeholder": "نام و نام خانوادگی متخلف"}),
            "region": forms.TextInput(attrs={"placeholder": "منطقه و روستا"}),
            "issuer_name": forms.TextInput(attrs={"placeholder": "نام صادر کننده اخطاریه"}),
            "archive_no": forms.TextInput(attrs={"placeholder": "شماره بایگانی"}),
        }
    utm_x = UTMDigitsField(
        label="UTM-X",
        digits=models.Announcement.UTM_X_DIGITS,
        example="456789",
        required=False,
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "dir": "ltr", "placeholder": "مثال: 456789", "data-numeric": "integer"}
        ),
    )
    utm_y = UTMDigitsField(
        label="UTM-Y",
        digits=models.Announcement.UTM_Y_DIGITS,
        example="3456789",
        required=False,
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "dir": "ltr", "placeholder": "مثال: 3456789", "data-numeric": "integer"}
        ),
    )
    violation_type = forms.ChoiceField(label="نوع تخلف", choices=VIOLATION_FORM_CHOICES)
    violation_type_other = forms.CharField(
        label="نوع تخلف (سایر)",
        required=False,
        max_length=150,
        widget=forms.TextInput(
            attrs={"placeholder": "نوع تخلف را وارد کنید", "data-other-input": "violation_type"}
        ),
    )


# ---------------------------------------------------------------------- بازدید
class VisitForm(BaseRecordForm):
    class Meta:
        model = models.Visit
        fields = [
            "visit_location",
            "date",
            "river",
            "inspector_name",
            "driver_name",
            "archive_no",
        ]
        widgets = {
            "visit_location": forms.TextInput(attrs={"placeholder": "محل بازدید"}),
            "inspector_name": forms.TextInput(attrs={"placeholder": "نام کارشناس بازدید کننده"}),
            "driver_name": forms.TextInput(attrs={"placeholder": "نام راننده"}),
            "archive_no": forms.TextInput(attrs={"placeholder": "شماره بایگانی"}),
        }


# -------------------------------------------------------------------- استعلام
class InquiryForm(BaseRecordForm):
    PERSON_NAME_FIELD = "applicant_name"

    class Meta:
        model = models.Inquiry
        fields = [
            "applicant_name",
            "date",
            "river",
            "region",
            "reference_authority",
            "samir_registered",
            "registered_by",
            "archive_no",
        ]
        widgets = {
            "applicant_name": forms.TextInput(attrs={"placeholder": "نام متقاضی"}),
            "region": forms.TextInput(attrs={"placeholder": "منطقه و روستا"}),
            "reference_authority": forms.TextInput(attrs={"placeholder": "مرجع استعلام گیرنده"}),
            "registered_by": forms.TextInput(attrs={"placeholder": "کاربر ثبت کننده"}),
            "archive_no": forms.TextInput(attrs={"placeholder": "شماره بایگانی"}),
        }

    samir_registered = SamirChoiceField(
        label="ثبت سامیر",
        choices=[("yes", "ثبت گردید"), ("no", "ثبت نگردید")],
        coerce=lambda value: value == "yes",
        empty_value=None,
        widget=forms.Select,
        error_messages={"required": "وضعیت ثبت سامیر را انتخاب کنید.", "invalid_choice": "گزینه معتبر نیست."},
    )


# ----------------------------------------------------------------------- ساماب
class SamabForm(BaseRecordForm):
    PERSON_NAME_FIELD = "applicant_name"

    class Meta:
        model = models.Samab
        fields = [
            "applicant_name",
            "date",
            "river",
            "region",
            "subscription_no",
            "opinion_no",
            "total_area",
            "flood_plain_area",
            "quantitative_buffer_area",
            "qualitative_buffer_area",
            "outside_buffer_area",
            "registered_by",
            "archive_no",
        ]
        widgets = {
            "applicant_name": forms.TextInput(attrs={"placeholder": "نام متقاضی"}),
            "region": forms.TextInput(attrs={"placeholder": "منطقه و روستا"}),
            "opinion_no": forms.TextInput(attrs={"placeholder": "شماره نظریه"}),
            "total_area": forms.TextInput(
                attrs={"inputmode": "decimal", "dir": "ltr", "placeholder": "مثال: 12.5", "data-numeric": "decimal"}
            ),
            "flood_plain_area": forms.TextInput(
                attrs={"inputmode": "decimal", "dir": "ltr", "placeholder": "مثال: 12.5", "data-numeric": "decimal"}
            ),
            "quantitative_buffer_area": forms.TextInput(
                attrs={"inputmode": "decimal", "dir": "ltr", "placeholder": "مثال: 12.5", "data-numeric": "decimal"}
            ),
            "qualitative_buffer_area": forms.TextInput(
                attrs={"inputmode": "decimal", "dir": "ltr", "placeholder": "مثال: 12.5", "data-numeric": "decimal"}
            ),
            "outside_buffer_area": forms.TextInput(
                attrs={"inputmode": "decimal", "dir": "ltr", "placeholder": "مثال: 12.5", "data-numeric": "decimal"}
            ),
            "registered_by": forms.TextInput(attrs={"placeholder": "کاربر ثبت کننده"}),
            "archive_no": forms.TextInput(attrs={"placeholder": "شماره بایگانی"}),
        }

    subscription_no = forms.IntegerField(
        label="شماره اشتراک",
        required=False,
        min_value=0,
        max_value=9223372036854775807,
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "dir": "ltr", "placeholder": "فقط عدد صحیح", "data-numeric": "integer"}
        ),
        error_messages={
            "invalid": "شماره اشتراک باید عدد صحیح باشد.",
            "min_value": "شماره اشتراک نمی‌تواند منفی باشد.",
            "max_value": "شماره اشتراک از محدوده مجاز بزرگ‌تر است.",
        },
    )


# -------------------------------------------------------------- اقدامات قضایی
class JudicialForm(ViolationFieldMixin, BaseRecordForm):
    PERSON_NAME_FIELD = "violator_name"

    class Meta:
        model = models.Judicial
        fields = [
            "violator_name",
            "date",
            "river",
            "region",
            "violation_type",
            "other_status",
            "archive_no",
        ]
        field_order = [
            "violator_name",
            "date",
            "river",
            "region",
            "violation_type",
            "statuses",
            "other_status",
            "archive_no",
        ]
        widgets = {
            "violator_name": forms.TextInput(attrs={"placeholder": "نام و نام خانوادگی متخلف"}),
            "region": forms.TextInput(attrs={"placeholder": "منطقه و روستا"}),
            "archive_no": forms.TextInput(attrs={"placeholder": "شماره بایگانی"}),
        }

    statuses = forms.MultipleChoiceField(
        label="آخرین وضعیت",
        choices=JUDICIAL_STATUS_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "form-check-input"}),
    )
    other_status = forms.CharField(
        label="شرح سایر وضعیت‌ها",
        required=False,
        max_length=255,
        widget=forms.TextInput(attrs={"placeholder": "شرح سایر وضعیت را وارد کنید"}),
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        instance = self.instance
        if instance and instance.pk and not self.is_bound:
            labels = instance.status_labels
            if not labels and instance.last_status:
                # سوابق قدیمی که وضعیت آن‌ها با گزینه‌های جدید منطبق نیست
                labels = [JUDICIAL_OTHER_LABEL]
                if not self.initial.get("other_status"):
                    self.initial["other_status"] = instance.last_status
            self.initial["statuses"] = labels

    def clean(self):
        cleaned = super().clean()
        selected = list(cleaned.get("statuses") or [])
        other_text = normalize_persian_text(cleaned.get("other_status") or "")
        if JUDICIAL_OTHER_LABEL in selected:
            if not other_text:
                self.add_error(
                    "other_status",
                    "وقتی گزینه «سایر» انتخاب می‌شود، وارد کردن شرح سایر وضعیت‌ها الزامی است.",
                )
        else:
            # با برداشتن تیک «سایر»، شرح قبلی نباید در رکورد باقی بماند
            other_text = ""
            cleaned["other_status"] = ""
        cleaned["statuses"] = selected
        self._other_status_text = other_text
        return cleaned

    def save(self, commit=True):
        record = super().save(commit=False)
        selected = self.cleaned_data.get("statuses") or []
        ordered = [label for label in JUDICIAL_STATUS_LABELS if label in selected]
        record.statuses = ",".join(ordered)
        record.other_status = getattr(self, "_other_status_text", "")
        # ستون آخرین وضعیت برای فهرست، جستجو و خروجی اکسل: بالاترین اولویت انتخاب‌شده
        record.last_status = ordered[-1] if ordered else ""
        if commit:
            record.save()
            self.save_m2m()
        return record


# -------------------------------------------------------------------- آزادسازی
class ReleaseForm(ViolationFieldMixin, BaseRecordForm):
    PERSON_NAME_FIELD = "violator_name"

    class Meta:
        model = models.Release
        fields = [
            "violator_name",
            "date",
            "river",
            "region",
            "violation_type",
            "released_area",
            "registered_by",
            "archive_no",
        ]
        widgets = {
            "violator_name": forms.TextInput(attrs={"placeholder": "نام و نام خانوادگی متخلف"}),
            "region": forms.TextInput(attrs={"placeholder": "منطقه و روستا"}),
            "registered_by": forms.TextInput(attrs={"placeholder": "کاربر ثبت کننده"}),
            "archive_no": forms.TextInput(attrs={"placeholder": "شماره بایگانی"}),
        }

    released_area = forms.DecimalField(
        label="مساحت آزادسازی شده (هکتار)",
        max_digits=14,
        decimal_places=2,
        min_value=0,
        widget=forms.TextInput(
            attrs={"inputmode": "decimal", "dir": "ltr", "placeholder": "مثال: 12.5", "data-numeric": "decimal"}
        ),
        error_messages={
            "invalid": "مساحت آزادسازی شده باید عدد باشد (ممیز اعشار با نقطه).",
            "required": "وارد کردن مساحت آزادسازی شده الزامی است.",
            "min_value": "مساحت آزادسازی شده نمی‌تواند منفی باشد.",
        },
    )


def form_for_section(section_key: str):
    from .registry import SECTIONS, form_for

    return form_for(SECTIONS[section_key])
