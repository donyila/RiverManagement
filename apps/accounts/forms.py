"""فرم‌های ورود و مدیریت کاربران."""
from __future__ import annotations

from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError

from apps.records.registry import ACCESS_CHOICES, ALL_ACCESS_KEYS

from .models import User


class LoginForm(AuthenticationForm):
    """فرم ورود فارسی با اعتبارسنجی و ظاهر هماهنگ."""

    username = forms.CharField(
        label="نام کاربری",
        widget=forms.TextInput(
            attrs={"class": "form-control", "placeholder": "نام کاربری", "autofocus": True, "dir": "ltr"}
        ),
        error_messages={"required": "نام کاربری را وارد کنید."},
    )
    password = forms.CharField(
        label="رمز عبور",
        widget=forms.PasswordInput(
            attrs={"class": "form-control", "placeholder": "رمز عبور", "autocomplete": "current-password", "dir": "ltr"}
        ),
        error_messages={"required": "رمز عبور را وارد کنید."},
    )
    error_messages = {
        "invalid_login": "نام کاربری یا رمز عبور اشتباه است.",
        "inactive": "حساب کاربری شما غیرفعال شده است؛ با مدیر سیستم تماس بگیرید.",
    }

    def clean(self):
        username = self.cleaned_data.get("username")
        password = self.cleaned_data.get("password")
        if username and password:
            candidate = User.objects.filter(username__iexact=username.strip()).first()
            if candidate and not candidate.is_active and candidate.check_password(password):
                raise ValidationError(self.error_messages["inactive"], code="inactive")
        return super().clean()


class UserForm(forms.ModelForm):
    """ایجاد و ویرایش کاربر توسط مدیر سیستم."""

    password = forms.CharField(
        label="رمز عبور",
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password", "dir": "ltr"}),
        help_text="برای ایجاد کاربر جدید الزامی است. در ویرایش، خالی گذاشتن آن به معنی عدم تغییر رمز است.",
    )
    password_confirm = forms.CharField(
        label="تکرار رمز عبور",
        required=False,
        widget=forms.PasswordInput(attrs={"class": "form-control", "autocomplete": "new-password", "dir": "ltr"}),
    )
    allowed_sections = forms.MultipleChoiceField(
        label="بخش‌های مجاز",
        required=False,
        choices=ACCESS_CHOICES,
        widget=forms.CheckboxSelectMultiple,
        help_text="برای کاربر عادی، بخش‌هایی که مجاز به مشاهده و ثبت اطلاعات است را انتخاب کنید.",
    )

    class Meta:
        model = User
        fields = ["username", "full_name", "role", "allowed_sections", "can_edit", "phone", "is_active"]
        widgets = {
            "username": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "full_name": forms.TextInput(attrs={"class": "form-control", "placeholder": "نام و نام خانوادگی"}),
            "role": forms.Select(attrs={"class": "form-select"}),
            "phone": forms.TextInput(attrs={"class": "form-control", "dir": "ltr"}),
            "can_edit": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "is_active": forms.CheckboxInput(attrs={"class": "form-check-input"}),
        }
        error_messages = {
            "username": {"unique": "این نام کاربری قبلاً ثبت شده است.", "required": "نام کاربری الزامی است."},
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["is_active"].initial = True
        if self.instance and self.instance.pk:
            self.fields["password"].label = "رمز عبور جدید"
            self.fields["allowed_sections"].initial = self.instance.allowed_sections or []

    def clean_username(self):
        return (self.cleaned_data.get("username") or "").strip().lower()

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("password_confirm")
        role = cleaned.get("role")
        sections = cleaned.get("allowed_sections") or []

        if not self.instance.pk and not password:
            self.add_error("password", "برای کاربر جدید تعیین رمز عبور الزامی است.")
        if password or confirm:
            if password != confirm:
                self.add_error("password_confirm", "رمز عبور و تکرار آن یکسان نیست.")
            elif password:
                try:
                    validate_password(password, self.instance)
                except ValidationError as exc:
                    self.add_error("password", " ".join(exc.messages))
        if role == User.Role.USER and not sections:
            self.add_error("allowed_sections", "برای کاربر عادی حداقل یک بخش مجاز انتخاب کنید.")
        if role == User.Role.MANAGER:
            cleaned["allowed_sections"] = list(ALL_ACCESS_KEYS)
        return cleaned

    def save(self, commit=True):
        user = super().save(commit=False)
        password = self.cleaned_data.get("password")
        if password:
            user.set_password(password)
        if commit:
            user.save()
        return user


class PasswordResetByManagerForm(forms.Form):
    password = forms.CharField(
        label="رمز عبور جدید",
        widget=forms.PasswordInput(attrs={"class": "form-control", "dir": "ltr", "autocomplete": "new-password"}),
    )
    password_confirm = forms.CharField(
        label="تکرار رمز عبور جدید",
        widget=forms.PasswordInput(attrs={"class": "form-control", "dir": "ltr", "autocomplete": "new-password"}),
    )

    def __init__(self, *args, user=None, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned = super().clean()
        password = cleaned.get("password")
        confirm = cleaned.get("password_confirm")
        if password and confirm and password != confirm:
            self.add_error("password_confirm", "رمز عبور و تکرار آن یکسان نیست.")
        elif password:
            try:
                validate_password(password, self.user)
            except ValidationError as exc:
                self.add_error("password", " ".join(exc.messages))
        return cleaned
