"""ماژول مرکزی اشخاص: فهرست، پرونده تجمیعی، سوابق هر بخش، خروجی‌ها و ادغام."""
from __future__ import annotations

import mimetypes
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, ProtectedError
from django.http import FileResponse, Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.core.models import AuditLog, log_action

from . import images as image_service
from . import person_files as person_file_service
from . import persons as person_service
from .exports import build_section_workbook
from .person_archive import EmptyPersonArchive, build_person_archive_response
from .models import PERSON_FILE_CATEGORIES, Person, PersonFile, Photo, PhotoSet
from .module_forms import PersonForm, PersonMergeForm
from .registry import SECTIONS, get_section
from .search import persian_regex

SECTION_KEY = "persons"
XLSX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _require_access(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.get_full_path()}")
    if not request.user.can_access(SECTION_KEY):
        raise PermissionDenied("شما به بخش اشخاص دسترسی ندارید.")
    return None


def _require_edit(request):
    if not request.user.can_edit_section(SECTION_KEY):
        raise PermissionDenied("شما اجازه ثبت یا ویرایش اشخاص را ندارید.")


def _content_disposition(filename: str) -> str:
    ascii_name = filename.encode("ascii", "ignore").decode().strip() or "export"
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"


def _accessible_section_meta(user) -> list[dict]:
    """بخش‌های دارای شخص که کاربر اجازه مشاهده آن‌ها را دارد."""
    items = []
    for key, _related, _field in person_service.PERSON_SOURCES:
        if not user.can_access(key):
            continue
        section = SECTIONS[key]
        items.append(
            {
                "key": key,
                "title": section["title"],
                "singular": section["singular"],
                "icon": section["icon"],
                "count_attr": f"{key}_count",
            }
        )
    return items


@login_required
def person_search(request):
    """جست‌وجوی سمت سرور اشخاص فقط بر اساس نام برای Autocomplete فرم‌ها."""
    if not request.user.can_access(SECTION_KEY):
        return JsonResponse(
            {"ok": False, "error": "شما به بخش اشخاص دسترسی ندارید.", "results": []}, status=403
        )
    query = (request.GET.get("q") or "").strip()[:200]
    normalized_length = len(person_service.normalize_person_name(query))
    if normalized_length < person_service.MIN_SEARCH_LENGTH:
        return JsonResponse(
            {
                "ok": True,
                "results": [],
                "min_length": person_service.MIN_SEARCH_LENGTH,
                "message": "برای جست‌وجو حداقل ۳ حرف وارد کنید.",
            }
        )
    results = person_service.search_persons(query, limit=person_service.SEARCH_RESULT_LIMIT)
    return JsonResponse(
        {
            "ok": True,
            "results": results,
            "min_length": person_service.MIN_SEARCH_LENGTH,
            "message": "" if results else "شخصی با این نام پیدا نشد",
        }
    )


@login_required
def persons_list(request):
    denied = _require_access(request)
    if denied:
        return denied

    query = (request.GET.get("q") or "").strip()
    sort = request.GET.get("sort") or "name"
    queryset = person_service.person_queryset_with_counts()
    if query:
        queryset = queryset.filter(full_name__iregex=persian_regex(query))
    ordering = {
        "name": ["full_name", "id"],
        "name_desc": ["-full_name", "-id"],
        "total": ["total_records", "full_name"],
        "total_desc": ["-total_records", "full_name"],
    }.get(sort, ["full_name", "id"])
    queryset = queryset.order_by(*ordering)

    try:
        per_page = int(request.GET.get("per_page", settings.DEFAULT_PAGE_SIZE))
    except (TypeError, ValueError):
        per_page = settings.DEFAULT_PAGE_SIZE
    if per_page not in settings.PAGE_SIZE_CHOICES:
        per_page = settings.DEFAULT_PAGE_SIZE
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    page_items = list(page.object_list)
    start = page.start_index() if page_items else 1
    for index, person in enumerate(page_items):
        person._row_number = start + index
        person.row_number = start + index

    section_columns = _accessible_section_meta(request.user)
    show_images = request.user.can_access("images")
    context = {
        "page_title": "اشخاص",
        "active_nav": SECTION_KEY,
        "page_obj": page,
        "persons": page_items,
        "total_count": paginator.count,
        "q": query,
        "sort": sort,
        "section_columns": section_columns,
        "show_images": show_images,
        "page_sizes": settings.PAGE_SIZE_CHOICES,
        "current_per_page": per_page,
        "can_edit": request.user.can_edit_section(SECTION_KEY),
        "can_delete": request.user.can_delete_section(SECTION_KEY),
        "can_access_images": request.user.can_access("images"),
    }
    return render(request, "records/persons_list.html", context)


@login_required
def persons_detail(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    person = get_object_or_404(Person, pk=pk)
    counts = person_service.person_counts(person)
    sections = []
    accessible_total = 0
    for key, _related, _field in person_service.PERSON_SOURCES:
        if not request.user.can_access(key):
            continue
        meta = SECTIONS[key]
        count = counts.get(key, 0)
        accessible_total += count
        sections.append(
            {
                "key": key,
                "title": meta["title"],
                "singular": meta["singular"],
                "icon": meta["icon"],
                "count": count,
                "list_url": reverse("person_section", args=[person.pk, key]),
                "export_url": reverse("person_export", args=[person.pk, key]),
            }
        )
    photo_sets = []
    if request.user.can_access("images"):
        photo_sets = list(
            person.photo_sets.select_related("person", "created_by")
            .annotate(photos_total=Count("photos"))
            .order_by("-date", "-id")
        )
        cover_map = {}
        if photo_sets:
            ids = [item.pk for item in photo_sets]
            for photo in Photo.objects.filter(photoset_id__in=ids).order_by("photoset_id", "id"):
                cover_map.setdefault(photo.photoset_id, photo)
        for item in photo_sets:
            item.cover_photo = cover_map.get(item.pk)
        accessible_total += len(photo_sets)
    person_files = list(
        person.files.select_related("uploaded_by").order_by("uploaded_at", "id")
    )
    person_file_groups = [
        {
            "key": category,
            "label": label,
            "files": [item for item in person_files if item.category == category],
        }
        for category, label in PERSON_FILE_CATEGORIES
    ]
    person_file_groups = [group for group in person_file_groups if group["files"]]
    context = {
        "page_title": f"پرونده شخص: {person.full_name}",
        "full_export_url": reverse("person_export_full", args=[person.pk]),
        "active_nav": SECTION_KEY,
        "person": person,
        "counts": counts,
        "sections": sections,
        "photo_sets": photo_sets,
        "person_files": person_files,
        "person_file_groups": person_file_groups,
        "accessible_total": accessible_total,
        "can_edit": request.user.can_edit_section(SECTION_KEY),
        "can_delete": request.user.can_delete_section(SECTION_KEY),
        "can_access_images": request.user.can_access("images"),
        "can_add_images": request.user.can_edit_section("images"),
        "images_export_url": reverse("person_export", args=[person.pk, "images"]),
    }
    return render(request, "records/person_detail.html", context)


@login_required
def person_section(request, pk, section):
    denied = _require_access(request)
    if denied:
        return denied
    if section not in person_service.PERSON_SECTION_KEYS:
        raise Http404("این بخش برای شخص وجود ندارد.")
    if not request.user.can_access(section):
        raise PermissionDenied("شما به این بخش دسترسی ندارید.")
    person = get_object_or_404(Person, pk=pk)
    section_meta = get_section(section)
    queryset = (
        person_service.records_for_person(person, section)
        .select_related("created_by", "updated_by")
        .prefetch_related("attachments")
        .order_by("-date", "-id")
    )
    try:
        per_page = int(request.GET.get("per_page", settings.DEFAULT_PAGE_SIZE))
    except (TypeError, ValueError):
        per_page = settings.DEFAULT_PAGE_SIZE
    if per_page not in settings.PAGE_SIZE_CHOICES:
        per_page = settings.DEFAULT_PAGE_SIZE
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(request.GET.get("page"))
    start = page.start_index() if page.object_list else 1
    for index, record in enumerate(page.object_list):
        record._row_number = start + index

    context = {
        "page_title": f"{section_meta['title']} {person.full_name}",
        "active_nav": SECTION_KEY,
        "person": person,
        "section": section_meta,
        "section_key": section,
        "records": page.object_list,
        "page_obj": page,
        "total_count": paginator.count,
        "page_sizes": settings.PAGE_SIZE_CHOICES,
        "current_per_page": per_page,
        "can_edit_records": request.user.can_edit_section(section),
        "can_delete_records": request.user.can_delete_section(section),
        "export_url": reverse("person_export", args=[person.pk, section]),
    }
    return render(request, "records/person_section.html", context)


@login_required
def person_export_full(request, pk):
    """خروجی جامع و ساختاریافته همه سوابق، پیوست‌ها و تصاویر شخص به‌صورت ZIP."""
    denied = _require_access(request)
    if denied:
        return denied
    person = get_object_or_404(Person, pk=pk)
    try:
        response = build_person_archive_response(person, request.user)
    except EmptyPersonArchive:
        messages.error(request, "این شخص در بخش‌های مجاز شما هیچ سابقه یا فایلی برای خروجی ندارد.")
        return redirect("persons_detail", pk=person.pk)
    log_action(
        request,
        AuditLog.Action.EXPORT,
        section=SECTION_KEY,
        obj=person,
        description="خروجی کامل پرونده شخص (ZIP)",
    )
    return response


@login_required
def person_export(request, pk, section):
    denied = _require_access(request)
    if denied:
        return denied
    person = get_object_or_404(Person, pk=pk)

    if section == "images":
        if not request.user.can_access("images"):
            raise PermissionDenied("شما به بخش تصاویر دسترسی ندارید.")
        photos = list(
            Photo.objects.filter(photoset__person=person)
            .select_related("photoset")
            .order_by("photoset__date", "photoset_id", "id")
        )
        if not photos:
            messages.error(request, "برای این شخص تصویری برای خروجی وجود ندارد.")
            return redirect("persons_detail", pk=person.pk)
        filename = f"{person.full_name} - تصاویر.zip"
        log_action(
            request,
            AuditLog.Action.EXPORT,
            section=SECTION_KEY,
            obj=person,
            description=f"خروجی ZIP تصاویر شخص ({len(photos)} تصویر)",
        )
        return image_service.build_zip_response(photos, filename)

    if section not in person_service.PERSON_SECTION_KEYS:
        raise Http404("بخش خروجی معتبر نیست.")
    if not request.user.can_access(section):
        raise PermissionDenied("شما به این بخش دسترسی ندارید.")
    section_meta = SECTIONS[section]
    queryset = person_service.records_for_person(person, section).order_by("-date", "-id")
    content = build_section_workbook(section, queryset, request.user, {"person": person.full_name})
    log_action(
        request,
        AuditLog.Action.EXPORT,
        section=SECTION_KEY,
        obj=person,
        description=f"خروجی اکسل {section_meta['title']} شخص",
    )
    filename = f"{person.full_name} - {section_meta['title']}.xlsx"
    response = HttpResponse(content, content_type=XLSX_CONTENT_TYPE)
    response["Content-Disposition"] = _content_disposition(filename)
    return response


def _person_file_context(person=None, extra=None) -> dict:
    """اطلاعات مشترک بخش فایل‌های پیوست در فرم ثبت/ویرایش شخص."""
    context = {
        "max_person_file_size_mb": settings.MAX_PERSON_FILE_SIZE_MB,
        "allowed_person_file_formats": person_file_service.allowed_formats_label(),
        "allowed_person_file_extensions": ",".join(sorted(person_file_service.allowed_extensions())),
        "allowed_person_file_accept": ",".join(
            f".{ext}" for ext in sorted(person_file_service.allowed_extensions())
        ),
        "existing_person_files": list(person.files.order_by("uploaded_at", "id")) if person else [],
        "person_file_categories": PERSON_FILE_CATEGORIES,
    }
    if extra:
        context.update(extra)
    return context


def _validate_new_person_files(request) -> tuple[list, list[str], list[str]]:
    """خواندن و اعتبارسنجی فایل‌های جدید و توضیحات مستقل هر فایل."""
    files = request.FILES.getlist("person_files")
    descriptions = request.POST.getlist("file_descriptions")
    errors: list[str] = []
    if len(descriptions) < len(files):
        descriptions.extend([""] * (len(files) - len(descriptions)))
    for uploaded in files:
        try:
            person_file_service.validate_person_file(uploaded)
        except ValidationError as exc:
            errors.extend(exc.messages)
    return files, descriptions[: len(files)], errors


@login_required
def person_create(request):
    denied = _require_access(request)
    if denied:
        return denied
    _require_edit(request)
    form = PersonForm(request.POST or None)
    new_files: list = []
    file_descriptions: list[str] = []
    file_errors: list[str] = []
    if request.method == "POST":
        new_files, file_descriptions, file_errors = _validate_new_person_files(request)
        for error in file_errors:
            form.add_error(None, error)
    if request.method == "POST" and form.is_valid() and not file_errors:
        try:
            with transaction.atomic():
                person = form.save(commit=False)
                person.created_by = request.user
                person.save()
                person_file_service.save_person_files(
                    person, new_files, file_descriptions, request.user
                )
        except ValidationError as exc:
            for error in exc.messages:
                form.add_error(None, error)
            messages.error(request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")
        else:
            log_action(
                request,
                AuditLog.Action.CREATE,
                section=SECTION_KEY,
                obj=person,
                description="ثبت شخص جدید" + (f" با {len(new_files)} فایل پیوست" if new_files else ""),
            )
            messages.success(request, f"شخص «{person.full_name}» با موفقیت ثبت شد.")
            return redirect("persons_detail", pk=person.pk)
    elif request.method == "POST" and (form.errors or file_errors):
        messages.error(request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")
    return render(
        request,
        "records/person_form.html",
        _person_file_context(
            extra={
                "page_title": "ثبت شخص جدید",
                "active_nav": SECTION_KEY,
                "form": form,
                "is_update": False,
                "similar_persons": form.similar_persons,
            }
        ),
    )


@login_required
def person_update(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    _require_edit(request)
    person = get_object_or_404(Person, pk=pk)
    form = PersonForm(request.POST or None, instance=person)
    new_files: list = []
    file_descriptions: list[str] = []
    file_errors: list[str] = []
    if request.method == "POST":
        new_files, file_descriptions, file_errors = _validate_new_person_files(request)
        for error in file_errors:
            form.add_error(None, error)
    if request.method == "POST" and form.is_valid() and not file_errors:
        remove_ids = []
        for raw_id in request.POST.getlist("remove_person_files"):
            try:
                remove_ids.append(int(raw_id))
            except (TypeError, ValueError):
                continue
        try:
            with transaction.atomic():
                person = form.save()
                person_file_service.save_person_files(
                    person, new_files, file_descriptions, request.user
                )
                if remove_ids:
                    person.files.filter(pk__in=remove_ids).delete()
        except ValidationError as exc:
            for error in exc.messages:
                form.add_error(None, error)
            messages.error(request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")
        else:
            log_action(
                request,
                AuditLog.Action.UPDATE,
                section=SECTION_KEY,
                obj=person,
                description="ویرایش اطلاعات شخص",
            )
            messages.success(request, "اطلاعات شخص به‌روزرسانی شد.")
            return redirect("persons_detail", pk=person.pk)
    elif request.method == "POST" and (form.errors or file_errors):
        messages.error(request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")
    return render(
        request,
        "records/person_form.html",
        _person_file_context(
            person,
            extra={
                "page_title": f"ویرایش شخص {person.full_name}",
                "active_nav": SECTION_KEY,
                "form": form,
                "is_update": True,
                "person": person,
                "similar_persons": form.similar_persons,
            },
        ),
    )


@login_required
def person_file_download(request, pk, file_pk):
    """دانلود امن فایل پیوست شخص با کنترل دسترسی و تطابق شناسه شخص و فایل."""
    denied = _require_access(request)
    if denied:
        return denied
    person = get_object_or_404(Person, pk=pk)
    person_file = get_object_or_404(PersonFile, pk=file_pk, person=person)
    try:
        file_handle = person_file.file.open("rb")
    except (FileNotFoundError, OSError, ValueError):
        raise Http404("فایل روی سرور یافت نشد.")
    content_type = (
        mimetypes.guess_type(person_file.original_name)[0] or "application/octet-stream"
    )
    response = FileResponse(file_handle, as_attachment=True, filename=person_file.original_name)
    response["Content-Type"] = content_type
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "no-store"
    return response


@login_required
def person_delete(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    if not request.user.can_delete_section(SECTION_KEY):
        raise PermissionDenied("حذف شخص فقط توسط مدیر سیستم امکان‌پذیر است.")
    person = get_object_or_404(Person, pk=pk)
    if request.method == "POST":
        if person.photo_sets.exists():
            messages.error(
                request,
                "این شخص مجموعه تصاویر دارد؛ ابتدا مجموعه‌ها را حذف یا به شخص دیگری منتقل/ادغام کنید. "
                "سوابق اصلی بخش‌ها حفظ می‌شوند و حذف نمی‌شوند.",
            )
            return redirect("persons_detail", pk=person.pk)
        label = person.full_name
        try:
            log_action(
                request,
                AuditLog.Action.DELETE,
                section=SECTION_KEY,
                object_id=person.pk,
                object_repr=label,
                description="حذف شخص (سوابق اصلی بخش‌ها حفظ شد)",
            )
            person.delete()
        except ProtectedError:
            messages.error(request, "حذف این شخص به دلیل وجود مجموعه تصاویر امکان‌پذیر نیست.")
            return redirect("persons_detail", pk=person.pk)
        messages.success(request, f"شخص «{label}» حذف شد؛ سوابق اصلی بخش‌ها حفظ شدند.")
        return redirect("persons_list")
    return render(
        request,
        "records/person_confirm_delete.html",
        {
            "page_title": "حذف شخص",
            "active_nav": SECTION_KEY,
            "person": person,
            "counts": person_service.person_counts(person),
        },
    )


@login_required
def person_merge(request):
    denied = _require_access(request)
    if denied:
        return denied
    _require_edit(request)
    initial = {}
    if request.GET.get("source"):
        initial["source"] = request.GET.get("source")
    form = PersonMergeForm(request.POST or None, initial=initial)
    if request.method == "POST":
        if form.is_valid():
            source = form.cleaned_data["source"]
            target = form.cleaned_data["target"]
            moved = person_service.merge_persons(source, target)
            log_action(
                request,
                AuditLog.Action.UPDATE,
                section=SECTION_KEY,
                obj=target,
                description=f"ادغام شخص «{source.full_name}» در «{target.full_name}»؛ جابه‌جایی {sum(moved.values())} سابقه",
            )
            record_count = sum(
                count for key, count in moved.items() if isinstance(count, int) and not isinstance(count, bool)
            )
            details = []
            if moved.get("father_name_transferred"):
                details.append("نام پدر منتقل شد")
            if moved.get("national_id_transferred"):
                details.append("کد ملی منتقل شد")
            if moved.get("national_id_conflict"):
                details.append("کد ملی شخص اصلی حفظ شد (تعارض کد ملی)")
            suffix = f" — {'؛ '.join(details)}" if details else ""
            messages.success(
                request,
                f"شخص «{source.full_name}» در «{target.full_name}» ادغام شد؛ "
                f"{record_count} سابقه منتقل شد و هیچ سابقه یا فایلی حذف نشد.{suffix}",
            )
            return redirect("persons_detail", pk=target.pk)
        messages.error(request, "ادغام انجام نشد؛ خطاهای فرم را اصلاح کنید.")
    return render(
        request,
        "records/person_merge.html",
        {
            "page_title": "ادغام اشخاص تکراری",
            "active_nav": SECTION_KEY,
            "form": form,
            "persons": Person.objects.order_by("full_name"),
        },
    )
