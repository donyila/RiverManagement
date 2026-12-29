"""فرم‌های ماژول تصاویر و اشخاص."""
from __future__ import annotations

from django import forms
from django.db import transaction
from django.urls import reverse

from apps.core.constants import (
    IMAGE_SUBJECT_FORM_CHOICES,
    IMAGE_SUBJECT_NAMES,
    OTHER_VALUE,
    RIVER_CHOICES,
    RIVER_FORM_CHOICES,
)
from apps.core.jalali import normalize_persian_text, to_jalali

from . import models
from .forms import JalaliDateField, existing_values
from .persons import (
    NATIONAL_ID_DUPLICATE_ERROR,
    NATIONAL_ID_FORMAT_ERROR,
    NATIONAL_ID_INVALID_ERROR,
    find_similar_persons,
    normalize_national_id,
    resolve_person,
    validate_national_id,
)


class PersonForm(forms.ModelForm):
    """ثبت و ویرایش شخص مرکزی با هشدار نام تکراری."""

    confirm_duplicate = forms.BooleanField(
        label="با وجود شخص مشابه، این شخص ثبت شود",
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )

    class Meta:
        model = models.Person
        fields = ["full_name", "father_name", "national_id", "description"]
        widgets = {
            "full_name": forms.TextInput(attrs={"placeholder": "نام و نام خانوادگی کامل"}),
            "father_name": forms.TextInput(attrs={"placeholder": "نام پدر (اختیاری)"}),
            "national_id": forms.TextInput(
                attrs={
                    "placeholder": "کد ملی ۱۰ رقمی (اختیاری)",
                    "dir": "ltr",
                    "inputmode": "numeric",
                    "maxlength": "10",
                    "autocomplete": "off",
                }
            ),
            "description": forms.Textarea(attrs={"rows": 3, "placeholder": "توضیحات اختیاری"}),
        }
        error_messages = {
            "full_name": {"required": "وارد کردن نام شخص الزامی است."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.similar_persons: list = []
        for name, field in self.fields.items():
            widget = field.widget
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = "form-check-input"
                continue
            css = widget.attrs.get("class", "")
            kind = " form-select" if isinstance(widget, forms.Select) else " form-control"
            if kind.strip() not in css:
                widget.attrs["class"] = f"{css}{kind}".strip()

    def clean_full_name(self):
        name = normalize_persian_text(self.cleaned_data.get("full_name") or "")
        if not name:
            raise forms.ValidationError("وارد کردن نام شخص الزامی است.")
        return name

    def clean_father_name(self):
        return normalize_persian_text(self.cleaned_data.get("father_name") or "")

    def clean_national_id(self):
        raw = self.cleaned_data.get("national_id")
        if not normalize_national_id(raw):
            return None
        try:
            value = validate_national_id(raw)
        except ValueError as exc:
            message = str(exc)
            if message == NATIONAL_ID_FORMAT_ERROR:
                raise forms.ValidationError(NATIONAL_ID_FORMAT_ERROR)
            raise forms.ValidationError(NATIONAL_ID_INVALID_ERROR)
        if value:
            queryset = models.Person.objects.filter(national_id=value)
            if self.instance and self.instance.pk:
                queryset = queryset.exclude(pk=self.instance.pk)
            if queryset.exists():
                raise forms.ValidationError(NATIONAL_ID_DUPLICATE_ERROR)
        return value

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get("full_name") or ""
        exclude_pk = self.instance.pk if self.instance and self.instance.pk else None
        self.similar_persons = find_similar_persons(name, exclude_pk=exclude_pk)
        if self.similar_persons and not cleaned.get("confirm_duplicate"):
            names = "، ".join(person.full_name for person in self.similar_persons)
            self.add_error(
                "full_name",
                f"شخصی با نام مشابه ({names}) از قبل ثبت شده است. برای جلوگیری از تکرار، "
                "از همان شخص استفاده کنید یا گزینه «ثبت با وجود شخص مشابه» را علامت بزنید.",
            )
        return cleaned


class PersonMergeForm(forms.Form):
    """انتخاب شخص مبدأ و مقصد برای ادغام بدون حذف سوابق."""

    source = forms.ModelChoiceField(queryset=models.Person.objects.none(), label="شخص تکراری (مبدأ)")
    target = forms.ModelChoiceField(queryset=models.Person.objects.none(), label="شخص اصلی (مقصد)")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = models.Person.objects.order_by("full_name")
        self.fields["source"].queryset = queryset
        self.fields["target"].queryset = queryset
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select"

    def clean(self):
        cleaned = super().clean()
        source = cleaned.get("source")
        target = cleaned.get("target")
        if source and target and source.pk == target.pk:
            self.add_error("target", "شخص مبدأ و مقصد نباید یکسان باشند.")
        return cleaned


class PhotoSetForm(forms.ModelForm):
    """اطلاعات یک مجموعه تصاویر: شخص اختیاری، رودخانه، منطقه، موضوع، تاریخ و توضیح کلی."""

    person = forms.ModelChoiceField(
        queryset=models.Person.objects.none(),
        required=False,
        label="شناسه شخص",
        widget=forms.HiddenInput(attrs={"data-person-id": "1"}),
    )
    person_create = forms.BooleanField(
        required=False, widget=forms.HiddenInput(attrs={"data-person-create": "1"})
    )
    person_selected = forms.BooleanField(
        required=False, widget=forms.HiddenInput(attrs={"data-person-selected": "1"})
    )
    person_name = forms.CharField(
        label="نام شخص",
        required=False,
        max_length=200,
        widget=forms.TextInput(
            attrs={
                "autocomplete": "off",
                "data-person-autocomplete": "1",
                "data-person-hidden": "id_person",
                "data-person-create-input": "id_person_create",
                "data-person-selected-input": "id_person_selected",
                "aria-autocomplete": "list",
                "aria-expanded": "false",
                "role": "combobox",
                "placeholder": "نام شخص (اختیاری) — حداقل ۳ حرف برای جست‌وجو",
            }
        ),
    )
    river = forms.ChoiceField(label="رودخانه", choices=RIVER_FORM_CHOICES)
    river_other = forms.CharField(
        label="نام رودخانه (سایر)",
        required=False,
        max_length=120,
        widget=forms.TextInput(attrs={"placeholder": "نام رودخانه را وارد کنید", "data-other-input": "river"}),
    )
    subject = forms.ChoiceField(label="موضوع", choices=IMAGE_SUBJECT_FORM_CHOICES)
    subject_other = forms.CharField(
        label="موضوع (سایر)",
        required=False,
        max_length=150,
        widget=forms.TextInput(attrs={"placeholder": "موضوع دلخواه را وارد کنید", "data-other-input": "subject"}),
    )
    date = JalaliDateField(label="تاریخ ثبت")
    region = forms.CharField(
        label="منطقه – روستا",
        required=True,
        max_length=200,
        widget=forms.TextInput(attrs={"placeholder": "منطقه یا روستا"}),
    )

    class Meta:
        model = models.PhotoSet
        fields = ["date", "river", "region", "subject", "description"]
        widgets = {
            "description": forms.Textarea(
                attrs={"rows": 3, "placeholder": "توضیحات کلی مجموعه تصاویر (اختیاری)"}
            ),
        }
        error_messages = {
            "region": {"required": "وارد کردن منطقه – روستا الزامی است."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["person"].queryset = models.Person.objects.order_by("full_name")
        self.fields["person_name"].widget.attrs["data-person-search-url"] = reverse("person_search")
        self.fields["river"].choices = self._river_choices()
        self._resolved_person = None
        self._new_person_name = ""
        self.linked_existing_person = False
        instance = self.instance
        if instance and instance.pk:
            if instance.date:
                self.initial["date"] = to_jalali(instance.date).strftime("%Y/%m/%d")
            if instance.person_id:
                self.initial["person"] = instance.person_id
                self.initial["person_name"] = instance.person.full_name
                attrs = self.fields["person_name"].widget.attrs
                attrs["data-person-initial-name"] = instance.person.full_name
                attrs["data-person-initial-id"] = str(instance.person_id)
            river = (instance.river or "").strip()
            if river and river not in [value for value, _ in RIVER_CHOICES]:
                self.initial["river"] = OTHER_VALUE
                self.initial["river_other"] = river
            subject = (instance.subject or "").strip()
            if subject and subject not in IMAGE_SUBJECT_NAMES:
                self.initial["subject"] = OTHER_VALUE
                self.initial["subject_other"] = subject
        self._apply_bootstrap()

    @staticmethod
    def _river_choices():
        names = [value for value, _ in RIVER_CHOICES]
        for value in existing_values("river"):
            if value not in names:
                names.append(value)
        return [(value, value) for value in names] + [(OTHER_VALUE, "سایر")]

    def _apply_bootstrap(self):
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, forms.HiddenInput):
                continue
            if isinstance(widget, forms.CheckboxInput):
                widget.attrs["class"] = "form-check-input"
                continue
            css = widget.attrs.get("class", "")
            kind = " form-select" if isinstance(widget, forms.Select) else " form-control"
            if kind.strip() not in css:
                widget.attrs["class"] = f"{css}{kind}".strip()
            if field.required and not isinstance(widget, forms.HiddenInput):
                widget.attrs["required"] = "required"

    def clean_date(self):
        value = self.cleaned_data.get("date")
        if value is None:
            raise forms.ValidationError("تاریخ ثبت الزامی است.")
        return value

    def clean(self):
        cleaned = super().clean()
        for field_name, other_name in (("river", "river_other"), ("subject", "subject_other")):
            value = (cleaned.get(field_name) or "").strip()
            if value == OTHER_VALUE:
                custom = normalize_persian_text(cleaned.get(other_name) or "")
                label = "نام رودخانه" if field_name == "river" else "موضوع"
                if not custom:
                    self.add_error(other_name, f"{label} را وارد کنید.")
                else:
                    cleaned[field_name] = custom
            elif value:
                cleaned[field_name] = normalize_persian_text(value)

        self._resolve_person_choice(cleaned)
        return cleaned

    def _resolve_person_choice(self, cleaned):
        """تعیین شخص اختیاری مجموعه تصاویر مطابق سازوکار یکپارچه فرم‌های دیگر."""
        from .persons import find_person_by_name

        person = cleaned.get("person")
        # متن نمایشی نام دست‌نخورده می‌ماند؛ یکسان‌سازی فقط برای مقایسه و اتصال است
        typed_name = (cleaned.get("person_name") or "").strip()
        create_new = bool(cleaned.get("person_create"))
        selected = bool(cleaned.get("person_selected"))
        instance = self.instance
        is_edit = bool(instance and instance.pk)
        instance_person = instance.person if (is_edit and instance.person_id) else None
        self._resolved_person = None
        self._new_person_name = ""
        self.linked_existing_person = False

        if selected and person is not None:
            cleaned["person_name"] = person.full_name
            self._resolved_person = person
            return

        if create_new and typed_name:
            existing = find_person_by_name(typed_name)
            if existing is not None:
                self._resolved_person = existing
                self.linked_existing_person = True
            else:
                self._new_person_name = typed_name
            cleaned["person_name"] = typed_name
            return

        if person is not None:
            self._resolved_person = person
            if not typed_name or not is_edit:
                cleaned["person_name"] = person.full_name
            else:
                cleaned["person_name"] = typed_name
            return

        if not typed_name:
            # نام شخص اختیاری است؛ خالی‌بودن آن یعنی بدون ارتباط با شخص
            return

        cleaned["person_name"] = typed_name
        exact = find_person_by_name(typed_name)
        if exact is not None:
            self._resolved_person = exact
        elif instance_person is not None:
            self._resolved_person = instance_person

    def save(self, commit=True):
        photoset = super().save(commit=False)
        if self._new_person_name:
            photoset.person = None
        else:
            photoset.person = self._resolved_person
        user = getattr(self, "current_user", None)
        if not photoset.pk:
            photoset.created_by = user
        photoset.updated_by = user
        if commit:
            with transaction.atomic():
                if self._new_person_name:
                    photoset.person = resolve_person(self._new_person_name)
                photoset.save()
        return photoset
