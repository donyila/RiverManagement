"""نمایش، ثبت، ویرایش، حذف، گالری و دریافت ZIP مجموعه تصاویر."""
from __future__ import annotations

import logging
import mimetypes
import os

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.core.constants import IMAGE_SUBJECT_NAMES, RIVER_NAMES
from apps.core.jalali import normalize_persian_text, parse_jalali
from apps.core.models import AuditLog, log_action

from . import images as image_service
from .forms import existing_values
from .models import Photo, PhotoSet
from .module_forms import PhotoSetForm
from .search import text_filter

logger = logging.getLogger(__name__)
SECTION_KEY = "images"


def _require_access(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.get_full_path()}")
    if not request.user.can_access(SECTION_KEY):
        raise PermissionDenied("شما به بخش تصاویر دسترسی ندارید.")
    return None


def _require_edit(request):
    if not request.user.can_edit_section(SECTION_KEY):
        raise PermissionDenied("شما اجازه ثبت یا ویرایش در بخش تصاویر را ندارید.")


def _gallery_rivers():
    names = list(RIVER_NAMES)
    for value in existing_values("river"):
        if value not in names:
            names.append(value)
    for value in PhotoSet.objects.exclude(river="").values_list("river", flat=True).distinct():
        value = (value or "").strip()
        if value and value not in names:
            names.append(value)
    return sorted(names)


def _gallery_subjects():
    names = list(IMAGE_SUBJECT_NAMES)
    for value in PhotoSet.objects.exclude(subject="").values_list("subject", flat=True).distinct():
        value = (value or "").strip()
        if value and value not in names:
            names.append(value)
    return names


def _attach_covers(photosets):
    """استخراج تصویر اول هر مجموعه در یک کوئری برای کارت‌های گالری."""
    ids = [item.pk for item in photosets]
    cover_map: dict[int, Photo] = {}
    if ids:
        for photo in Photo.objects.filter(photoset_id__in=ids).order_by("photoset_id", "id"):
            cover_map.setdefault(photo.photoset_id, photo)
    for item in photosets:
        item.cover_photo = cover_map.get(item.pk)


def _validate_uploads(uploads) -> list[str]:
    errors: list[str] = []
    for upload in uploads:
        try:
            image_service.validate_image(upload)
        except ValidationError as exc:
            errors.extend(exc.messages)
    return errors


@login_required
def images_list(request):
    denied = _require_access(request)
    if denied:
        return denied

    params = request.GET
    q = (params.get("q") or "").strip()
    river = (params.get("river") or "").strip()
    region = (params.get("region") or "").strip()
    subject = (params.get("subject") or "").strip()
    date_from_raw = (params.get("date_from") or "").strip()
    date_to_raw = (params.get("date_to") or "").strip()
    sort = params.get("sort") or "newest"

    queryset = PhotoSet.objects.select_related("person", "created_by", "updated_by").annotate(
        photos_total=Count("photos")
    )
    if q:
        queryset = queryset.filter(text_filter(["person__full_name", "region", "subject", "description"], q))
    if river:
        queryset = queryset.filter(text_filter(["river"], river))
    if region:
        queryset = queryset.filter(text_filter(["region"], region))
    if subject:
        queryset = queryset.filter(text_filter(["subject"], subject))
    date_from = date_to = None
    date_errors = []
    if date_from_raw:
        try:
            date_from = parse_jalali(date_from_raw, "از تاریخ")
        except ValidationError as exc:
            date_errors.extend(exc.messages)
    if date_to_raw:
        try:
            date_to = parse_jalali(date_to_raw, "تا تاریخ")
        except ValidationError as exc:
            date_errors.extend(exc.messages)
    if date_from:
        queryset = queryset.filter(date__gte=date_from)
    if date_to:
        queryset = queryset.filter(date__lte=date_to)
    queryset = queryset.order_by("date", "id") if sort == "oldest" else queryset.order_by("-date", "-id")

    try:
        per_page = int(params.get("per_page", settings.DEFAULT_PAGE_SIZE))
    except (TypeError, ValueError):
        per_page = settings.DEFAULT_PAGE_SIZE
    if per_page not in settings.PAGE_SIZE_CHOICES:
        per_page = settings.DEFAULT_PAGE_SIZE
    paginator = Paginator(queryset, per_page)
    page = paginator.get_page(params.get("page"))
    page_items = list(page.object_list)
    _attach_covers(page_items)

    context = {
        "page_title": "تصاویر",
        "active_nav": SECTION_KEY,
        "page_obj": page,
        "photosets": page_items,
        "total_count": paginator.count,
        "q": q,
        "filters": {
            "river": river,
            "region": region,
            "subject": subject,
            "date_from": date_from_raw,
            "date_to": date_to_raw,
            "sort": sort,
        },
        "rivers": _gallery_rivers(),
        "subjects": _gallery_subjects(),
        "page_sizes": settings.PAGE_SIZE_CHOICES,
        "current_per_page": per_page,
        "can_edit": request.user.can_edit_section(SECTION_KEY),
        "can_delete": request.user.can_delete_section(SECTION_KEY),
        "can_access_persons": request.user.can_access("persons"),
        "date_errors": date_errors,
        "max_size_mb": settings.MAX_IMAGE_SIZE_MB,
        "max_images": settings.MAX_IMAGES_PER_SET,
    }
    return render(request, "records/images_list.html", context)


@login_required
def images_detail(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    photoset = get_object_or_404(
        PhotoSet.objects.select_related("person", "created_by", "updated_by").prefetch_related("photos"),
        pk=pk,
    )
    context = {
        "page_title": f"مجموعه تصاویر {photoset.person.full_name if photoset.person else 'بدون شخص'}",
        "active_nav": SECTION_KEY,
        "photoset": photoset,
        "photos": list(photoset.photos.all()),
        "can_edit": request.user.can_edit_section(SECTION_KEY),
        "can_delete": request.user.can_delete_section(SECTION_KEY),
        "can_view_person": request.user.can_access("persons"),
    }
    return render(request, "records/images_detail.html", context)


@login_required
def images_create(request):
    denied = _require_access(request)
    if denied:
        return denied
    _require_edit(request)

    form = PhotoSetForm(request.POST or None)
    errors: list[str] = []
    if request.method == "POST":
        uploads = request.FILES.getlist("images")
        descriptions = request.POST.getlist("image_descriptions")
        if not uploads:
            errors.append("حداقل یک تصویر را انتخاب کنید.")
        limit = image_service.max_images_per_set()
        if len(uploads) > limit:
            errors.append(f"حداکثر {limit} تصویر در هر مجموعه مجاز است.")
        errors.extend(_validate_uploads(uploads))
        if form.is_valid() and not errors:
            photoset = None
            try:
                with transaction.atomic():
                    form.current_user = request.user
                    photoset = form.save()
                    for index, upload in enumerate(uploads):
                        description = descriptions[index] if index < len(descriptions) else ""
                        image_service.save_photo(photoset, upload, description, request.user)
            except ValidationError as exc:
                errors.extend(exc.messages)
            if not errors and photoset is not None:
                log_action(
                    request,
                    AuditLog.Action.CREATE,
                    section=SECTION_KEY,
                    obj=photoset,
                    description=f"ثبت مجموعه تصاویر با {len(uploads)} تصویر",
                )
                messages.success(request, "مجموعه تصاویر با موفقیت ثبت شد.")
                if form.linked_existing_person and photoset.person:
                    messages.info(
                        request,
                        f"شخص «{photoset.person.full_name}» از قبل در سامانه وجود داشت و به همان شخص متصل شد.",
                    )
                return redirect("images_detail", pk=photoset.pk)
        if errors:
            for error in errors:
                form.add_error(None, error)
        if form.errors:
            messages.error(request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")

    context = {
        "page_title": "ثبت مجموعه تصاویر",
        "active_nav": SECTION_KEY,
        "form": form,
        "is_update": False,
        "max_size_mb": settings.MAX_IMAGE_SIZE_MB,
        "max_images": settings.MAX_IMAGES_PER_SET,
        "allowed_extensions": "، ".join(ext.upper() for ext in settings.IMAGE_EXTENSIONS),
        "existing_photos": [],
    }
    return render(request, "records/images_form.html", context)


@login_required
def images_update(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    _require_edit(request)
    photoset = get_object_or_404(PhotoSet.objects.select_related("person"), pk=pk)
    form = PhotoSetForm(request.POST or None, instance=photoset)
    existing_photos = list(photoset.photos.all())
    errors: list[str] = []

    if request.method == "POST":
        remove_ids = set()
        for raw in request.POST.getlist("remove_photos"):
            if str(raw).isdigit():
                remove_ids.add(int(raw))
        uploads = request.FILES.getlist("images")
        descriptions = request.POST.getlist("image_descriptions")
        remaining = [photo for photo in existing_photos if photo.pk not in remove_ids]
        limit = image_service.max_images_per_set()
        if len(remaining) + len(uploads) > limit:
            errors.append(f"حداکثر {limit} تصویر در هر مجموعه مجاز است.")
        errors.extend(_validate_uploads(uploads))
        if form.is_valid() and not errors:
            try:
                with transaction.atomic():
                    form.current_user = request.user
                    photoset = form.save()
                    for photo in existing_photos:
                        if photo.pk in remove_ids:
                            photo.delete()
                            continue
                        new_description = request.POST.get(f"photo_description_{photo.pk}")
                        if new_description is not None:
                            cleaned_description = new_description.strip()
                            if cleaned_description != photo.description:
                                photo.description = cleaned_description
                                photo.save(update_fields=["description"])
                    for index, upload in enumerate(uploads):
                        description = descriptions[index] if index < len(descriptions) else ""
                        image_service.save_photo(photoset, upload, description, request.user)
            except ValidationError as exc:
                errors.extend(exc.messages)
            if not errors:
                log_action(
                    request,
                    AuditLog.Action.UPDATE,
                    section=SECTION_KEY,
                    obj=photoset,
                    description="ویرایش مجموعه تصاویر",
                )
                messages.success(request, "اطلاعات مجموعه تصاویر به‌روزرسانی شد.")
                if form.linked_existing_person and photoset.person:
                    messages.info(
                        request,
                        f"شخص «{photoset.person.full_name}» از قبل در سامانه وجود داشت و به همان شخص متصل شد.",
                    )
                return redirect("images_detail", pk=photoset.pk)
        if errors:
            for error in errors:
                form.add_error(None, error)
        if form.errors:
            messages.error(request, "فرم دارای خطاست؛ لطفاً موارد مشخص‌شده را اصلاح کنید.")
        existing_photos = list(photoset.photos.all())

    context = {
        "page_title": "ویرایش مجموعه تصاویر",
        "active_nav": SECTION_KEY,
        "form": form,
        "is_update": True,
        "photoset": photoset,
        "max_size_mb": settings.MAX_IMAGE_SIZE_MB,
        "max_images": settings.MAX_IMAGES_PER_SET,
        "allowed_extensions": "، ".join(ext.upper() for ext in settings.IMAGE_EXTENSIONS),
        "existing_photos": existing_photos,
    }
    return render(request, "records/images_form.html", context)


@login_required
def images_delete(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    if not request.user.can_delete_section(SECTION_KEY):
        raise PermissionDenied("حذف مجموعه تصاویر فقط توسط مدیر سیستم امکان‌پذیر است.")
    photoset = get_object_or_404(PhotoSet.objects.select_related("person"), pk=pk)
    if request.method == "POST":
        label = str(photoset)
        count = photoset.photos.count()
        log_action(
            request,
            AuditLog.Action.DELETE,
            section=SECTION_KEY,
            object_id=photoset.pk,
            object_repr=label,
            description=f"حذف مجموعه تصاویر با {count} تصویر",
        )
        photoset.delete()
        messages.success(request, "مجموعه تصاویر و فایل‌های آن حذف شد.")
        return redirect("images_list")
    return render(
        request,
        "records/images_confirm_delete.html",
        {"page_title": "حذف مجموعه تصاویر", "active_nav": SECTION_KEY, "photoset": photoset},
    )


@require_POST
@login_required
def photo_delete(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    _require_edit(request)
    photo = get_object_or_404(Photo.objects.select_related("photoset"), pk=pk)
    photoset = photo.photoset
    name = photo.original_name
    log_action(
        request,
        AuditLog.Action.DELETE,
        section=SECTION_KEY,
        object_id=photoset.pk,
        object_repr=str(photoset),
        description=f"حذف تصویر «{name}» از مجموعه",
    )
    photo.delete()
    messages.success(request, f"تصویر «{name}» حذف شد.")
    return redirect("images_detail", pk=photoset.pk)


@login_required
def images_zip(request, pk):
    denied = _require_access(request)
    if denied:
        return denied
    photoset = get_object_or_404(PhotoSet.objects.select_related("person"), pk=pk)
    photos = list(photoset.photos.all())
    if not photos:
        messages.error(request, "این مجموعه تصویری برای دریافت ZIP ندارد.")
        return redirect("images_detail", pk=photoset.pk)
    filename = image_service.photoset_zip_filename(photoset)
    log_action(
        request,
        AuditLog.Action.EXPORT,
        section=SECTION_KEY,
        obj=photoset,
        description=f"دریافت ZIP شامل {len(photos)} تصویر",
    )
    return image_service.build_zip_response(photos, filename)


def _photo_file_response(photo, *, thumbnail: bool = False):
    field_file = photo.thumbnail if (thumbnail and photo.thumbnail) else photo.file
    if not field_file:
        raise Http404("فایل تصویر یافت نشد.")
    try:
        handle = field_file.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404("فایل تصویر روی سرور یافت نشد.")
    extension = os.path.splitext(field_file.name)[1].lower()
    content_type = mimetypes.guess_type(f"file{extension}")[0] or "application/octet-stream"
    response = FileResponse(handle, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Content-Disposition"] = f'inline; filename="photo{extension}"'
    response["Cache-Control"] = "private, max-age=3600"
    return response


@login_required
def photo_image(request, pk):
    if not (request.user.can_access(SECTION_KEY) or request.user.can_access("persons")):
        raise PermissionDenied("شما به این تصویر دسترسی ندارید.")
    photo = get_object_or_404(Photo, pk=pk)
    return _photo_file_response(photo)


@login_required
def photo_thumbnail(request, pk):
    if not (request.user.can_access(SECTION_KEY) or request.user.can_access("persons")):
        raise PermissionDenied("شما به این تصویر دسترسی ندارید.")
    photo = get_object_or_404(Photo, pk=pk)
    return _photo_file_response(photo, thumbnail=True)
