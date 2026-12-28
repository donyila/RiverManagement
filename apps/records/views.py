"""نمایش، ثبت، ویرایش و حذف سوابق شش بخش و دانلود فایل‌های پیوست."""
from __future__ import annotations

import logging
import mimetypes
import os
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import ProtectedError
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from apps.core.jalali import format_number
from apps.core.models import AuditLog, log_action

from . import attachments as attachment_service
from . import forms as record_forms
from .models import Attachment
from .pdf_import import PdfImportError, extract_visit_data
from .samab_pdf_import import extract_samab_data, samab_form_values
from .registry import SECTIONS, get_section
from .search import apply_filters, parse_filters, persian_regex, rivers_in_use

logger = logging.getLogger(__name__)


def requested_section(request, section_key: str) -> dict:
    section = get_section(section_key)
    if not request.user.can_access(section_key):
        raise PermissionDenied("شما به این بخش دسترسی ندارید.")
    return section


class SectionAccessMixin(LoginRequiredMixin):
    section_key = None

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.section_key = kwargs.get("section") or self.section_key
        self.section = requested_section(request, self.section_key)
        self.model = self.section["model"]
        return super().dispatch(request, *args, **kwargs)


SORTABLE_EXTRA = {
    "row_number": "id",
    "persian_date": "date",
    "subscription_no_display": "subscription_no",
}


class RecordListView(SectionAccessMixin, ListView):
    template_name = "records/record_list.html"
    context_object_name = "records"
    paginate_by = settings.DEFAULT_PAGE_SIZE

    def get_paginate_by(self, queryset):
        try:
            size = int(self.request.GET.get("per_page", self.paginate_by))
        except (TypeError, ValueError):
            return self.paginate_by
        return size if size in settings.PAGE_SIZE_CHOICES else self.paginate_by

    def get_ordering(self):
        allowed = {field.name for field in self.model._meta.fields}
        allowed.update(SORTABLE_EXTRA)
        field = self.request.GET.get("sort", "date")
        if field not in allowed:
            field = "date"
        field = SORTABLE_EXTRA.get(field, field)
        direction = self.request.GET.get("dir", "desc")
        prefix = "" if direction == "asc" else "-"
        return [f"{prefix}{field}", f"{prefix}id"]

    def get_queryset(self):
        self.filters = parse_filters(self.request.GET)
        queryset = self.model.objects.select_related("created_by", "updated_by").prefetch_related("attachments")
        queryset = apply_filters(queryset, self.section, self.filters)
        return queryset.order_by(*self.get_ordering())

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        page = context["page_obj"]
        if page:
            start = page.start_index()
            for index, record in enumerate(page.object_list):
                record._row_number = start + index
        context.update(
            {
                "section": self.section,
                "section_key": self.section_key,
                "active_section": self.section_key,
                "active_nav": self.section_key,
                "filters": self.filters,
                "q": self.filters.get("q", ""),
                "rivers": rivers_in_use(),
                "violation_types": record_forms.existing_values("violation_type"),
                "can_edit": self.request.user.can_edit_section(self.section_key),
                "can_delete": self.request.user.can_delete_section(self.section_key),
                "total_count": context["paginator"].count if context.get("paginator") else 0,
                "page_sizes": settings.PAGE_SIZE_CHOICES,
                "current_per_page": self.get_paginate_by(None),
                "year_choices": self._year_choices(),
                "sort_field": self.request.GET.get("sort", "date"),
                "sort_dir": self.request.GET.get("dir", "desc"),
                "violation_names": record_forms.existing_values("violation_type"),
            }
        )
        return context

    def _year_choices(self):
        from apps.core.jalali import to_jalali

        years = set()
        for value in self.model.objects.values_list("date", flat=True):
            if value:
                years.add(to_jalali(value).year)
        return sorted(years, reverse=True)


class RecordFormViewMixin(SectionAccessMixin):
    template_name = "records/record_form.html"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.section_key = kwargs.get("section") or self.section_key
        if not request.user.can_access(self.section_key):
            raise PermissionDenied("شما به این بخش دسترسی ندارید.")
        if not request.user.can_edit_section(self.section_key):
            raise PermissionDenied("شما اجازه ثبت یا ویرایش در این بخش را ندارید.")
        return super().dispatch(request, *args, **kwargs)

    def get_form_class(self):
        self.form_class = record_forms.form_for_section(self.section_key)
        return self.form_class

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update(
            {
                "section": self.section,
                "section_key": self.section_key,
                "is_update": bool(getattr(self, "object", None) and self.object.pk),
                "max_size_mb": settings.MAX_ATTACHMENT_SIZE_MB,
                "allowed_formats": "، ".join(ext.upper() for ext in settings.ATTACHMENT_EXTENSIONS),
            }
        )
        return context

    def _check_edit_permission(self):
        if not self.request.user.can_edit_section(self.section_key):
            raise PermissionDenied("شما اجازه ثبت یا ویرایش در این بخش را ندارید.")

    def form_invalid(self, form):
        messages.error(self.request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")
        return super().form_invalid(form)

    def handle_attachments(self, record, form):
        removed_ids = form.cleaned_data.get("remove_attachments") or []
        if removed_ids:
            queryset = record.attachments.filter(pk__in=[int(pk) for pk in removed_ids if str(pk).isdigit()])
            for attachment in queryset:
                attachment_service.delete_attachment(attachment)
            if removed_ids:
                log_action(
                    self.request,
                    AuditLog.Action.ATTACHMENT,
                    section=self.section_key,
                    obj=record,
                    description=f"{len(removed_ids)} فایل پیوست حذف شد.",
                )
        new_files = form.cleaned_data.get("files") or []
        saved = attachment_service.save_attachments(record, new_files, self.request.user)
        if saved:
            log_action(
                self.request,
                AuditLog.Action.ATTACHMENT,
                section=self.section_key,
                obj=record,
                description=f"{len(saved)} فایل پیوست بارگذاری شد.",
            )

    def save_record(self, form):
        form.current_user = self.request.user
        record = form.save()
        try:
            self.handle_attachments(record, form)
        except ValidationError as exc:
            messages.error(self.request, " ".join(exc.messages))
        return record


class RecordCreateView(RecordFormViewMixin, CreateView):
    model = None

    def form_valid(self, form):
        self.object = self.save_record(form)
        log_action(
            self.request,
            AuditLog.Action.CREATE,
            section=self.section_key,
            obj=self.object,
        )
        messages.success(self.request, f"«{self.section['singular']}» با موفقیت ثبت شد.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse("record_detail", args=[self.section_key, self.object.pk])


class RecordUpdateView(RecordFormViewMixin, UpdateView):
    model = None

    def get_queryset(self):
        return self.model.objects.all()

    def form_valid(self, form):
        self.object = self.save_record(form)
        log_action(
            self.request,
            AuditLog.Action.UPDATE,
            section=self.section_key,
            obj=self.object,
            description="ویرایش رکورد",
        )
        messages.success(self.request, "اطلاعات رکورد با موفقیت به‌روزرسانی شد.")
        return redirect(self.get_success_url())

    def get_success_url(self):
        return reverse("record_detail", args=[self.section_key, self.object.pk])


class RecordDetailView(SectionAccessMixin, DetailView):
    template_name = "records/record_detail.html"
    context_object_name = "record"

    def get_queryset(self):
        return self.model.objects.select_related("created_by", "updated_by")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        record = self.object
        attachments = record.attachments.select_related("uploaded_by")
        history = AuditLog.objects.filter(
            section=self.section_key, object_id=str(record.pk)
        ).select_related("user")[:20]
        context.update(
            {
                "section": self.section,
                "section_key": self.section_key,
                "attachments": attachments,
                "history": history,
                "can_edit": self.request.user.can_edit_section(self.section_key),
                "can_delete": self.request.user.can_delete_section(self.section_key),
                "detail_fields": self.section["detail_fields"],
                "record_person": getattr(record, "person", None),
                "can_view_person": self.request.user.can_access("persons"),
                "released_area": format_number(getattr(record, "released_area", None), 2)
                if self.section_key == "release"
                else None,
            }
        )
        return context


class RecordDeleteView(SectionAccessMixin, DeleteView):
    template_name = "records/record_confirm_delete.html"
    context_object_name = "record"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)
        self.section_key = kwargs.get("section") or self.section_key
        if not request.user.can_delete_section(self.section_key):
            raise PermissionDenied("حذف رکورد فقط توسط مدیر سیستم امکان‌پذیر است.")
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return self.model.objects.all()

    def form_valid(self, form):
        record = self.get_object()
        label = str(record)
        for attachment in list(record.attachments.all()):
            attachment_service.delete_attachment(attachment)
        log_action(
            self.request,
            AuditLog.Action.DELETE,
            section=self.section_key,
            object_id=record.pk,
            object_repr=label,
            description="حذف رکورد",
        )
        record.delete()
        messages.success(self.request, "رکورد و فایل‌های پیوست آن حذف شد.")
        return redirect("record_list", section=self.section_key)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.update({"section": self.section, "section_key": self.section_key})
        return context


def attachment_download(request, pk):
    """دانلود امن فایل پیوست با کنترل دسترسی به بخش مربوطه."""
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={quote(request.get_full_path())}")
    attachment = get_object_or_404(Attachment, pk=pk)
    if not attachment_service.attachment_owner_allowed(request.user, attachment):
        raise PermissionDenied("شما به این فایل دسترسی ندارید.")
    try:
        file_handle = attachment.file.open("rb")
    except FileNotFoundError:
        raise Http404("فایل روی سرور یافت نشد.")
    content_type = mimetypes.guess_type(attachment.original_name)[0] or "application/octet-stream"
    response = FileResponse(file_handle, as_attachment=True, filename=attachment.original_name)
    response["Content-Type"] = content_type
    response["X-Content-Type-Options"] = "nosniff"
    return response


def visit_form_values(data: dict) -> dict:
    """تبدیل خروجی استخراج PDF به مقادیر قابل درج در فیلدهای فرم بازدید."""
    from apps.core.constants import OTHER_VALUE, RIVER_NAMES

    river = (data.get("river") or "").strip()
    standard = river in RIVER_NAMES
    return {
        "visit_location": "، ".join(data.get("place") or [])[:255],
        "date": data.get("date") or "",
        "river": river if standard else (OTHER_VALUE if river else ""),
        "river_other": "" if standard else river,
        "inspector_name": "، ".join(data.get("inspector") or [])[:200],
        "driver_name": (data.get("driver") or "")[:200],
    }


@require_POST
def visit_pdf_extract(request):
    """استخراج اطلاعات جدول گزارش بازدید از PDF بدون ایجاد هیچ رکوردی."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"ok": False, "error": "برای استفاده از این قابلیت باید وارد سامانه شوید."}, status=403
        )
    if not request.user.can_edit_section("visit"):
        raise PermissionDenied("شما اجازه ثبت یا ویرایش در این بخش را ندارید.")

    upload = request.FILES.get("pdf")
    if upload is None:
        return JsonResponse({"ok": False, "error": "فایلی برای پردازش ارسال نشد."}, status=400)
    if os.path.splitext(upload.name or "")[1].lower() != ".pdf":
        return JsonResponse(
            {"ok": False, "error": "فرمت فایل نامعتبر است؛ فقط فایل PDF پذیرفته می‌شود."}, status=400
        )
    try:
        attachment_service.validate_upload(upload)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": " ".join(exc.messages)}, status=400)

    try:
        data = extract_visit_data(upload.read())
    except PdfImportError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        logger.exception("خطای غیرمنتظره در استخراج اطلاعات PDF بازدید")
        return JsonResponse({"ok": False, "error": "استخراج اطلاعات با خطا مواجه شد."}, status=400)
    finally:
        upload.seek(0)
    return JsonResponse({"ok": True, "data": visit_form_values(data)})


@require_POST
def samab_pdf_extract(request):
    """استخراج اطلاعات گزارش ساماب از PDF بدون ایجاد هیچ رکوردی."""
    if not request.user.is_authenticated:
        return JsonResponse(
            {"ok": False, "error": "برای استفاده از این قابلیت باید وارد سامانه شوید."}, status=403
        )
    if not request.user.can_edit_section("samab"):
        raise PermissionDenied("شما اجازه ثبت یا ویرایش در این بخش را ندارید.")

    upload = request.FILES.get("pdf")
    if upload is None:
        return JsonResponse({"ok": False, "error": "فایلی برای پردازش ارسال نشد."}, status=400)
    if os.path.splitext(upload.name or "")[1].lower() != ".pdf":
        return JsonResponse(
            {"ok": False, "error": "فرمت فایل نامعتبر است؛ فقط فایل PDF پذیرفته می‌شود."}, status=400
        )
    try:
        attachment_service.validate_upload(upload)
    except ValidationError as exc:
        return JsonResponse({"ok": False, "error": " ".join(exc.messages)}, status=400)

    try:
        data = extract_samab_data(upload.read())
    except PdfImportError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)
    except Exception:
        logger.exception("خطای غیرمنتظره در استخراج اطلاعات PDF ساماب")
        return JsonResponse({"ok": False, "error": "استخراج اطلاعات با خطا مواجه شد."}, status=400)
    finally:
        upload.seek(0)
    return JsonResponse({"ok": True, "data": samab_form_values(data)})


def section_export(request, section):
    """خروجی اکسل مستقل یک بخش با اعمال فیلترهای فعلی."""
    from django.http import HttpResponse

    from .exports import build_section_workbook, export_filename

    section_meta = requested_section(request, section)
    filters = parse_filters(request.GET)
    queryset = apply_filters(
        section_meta["model"].objects.select_related("created_by", "updated_by"), section_meta, filters
    ).order_by("-date", "-id")
    content = build_section_workbook(section, queryset, request.user, filters)
    log_action(
        request,
        AuditLog.Action.EXPORT,
        section=section,
        description=f"خروجی اکسل {queryset.count()} رکورد",
    )
    response = HttpResponse(
        content,
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{export_filename(section)}"'
    return response
