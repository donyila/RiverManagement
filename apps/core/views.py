"""نمایش‌های هسته: داشبورد، آمار، جستجو، گزارش‌گیری، تاریخچه و پشتیبان‌گیری."""
from __future__ import annotations

import json
import tempfile
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.records import exports as export_module
from apps.records.registry import SECTIONS, SECTION_CHOICES
from apps.records.search import (
    apply_filters,
    candidate_sections,
    has_filters,
    parse_filters,
    rivers_in_use,
    search_records,
)

from . import backup as backup_service
from . import stats
from .forms import BackupUploadForm, ReportForm
from .jalali import to_persian_digits
from .models import AuditLog, log_action


def manager_required(view):
    """دسترسی فقط برای مدیر سیستم؛ کاربر واردشده غیرمجاز پاسخ ۴۰۳ می‌گیرد."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not request.user.is_manager:
            raise PermissionDenied("این بخش فقط برای مدیر سیستم قابل دسترسی است.")
        return view(request, *args, **kwargs)

    return wrapper


@login_required
def dashboard(request):
    year = (request.GET.get("year") or "").strip()
    river = (request.GET.get("river") or "").strip()
    context = stats.dashboard_context(request.user, year=year or None, river=river or None)
    context.update(
        {
            "page_title": "داشبورد",
            "active_nav": "dashboard",
            "rivers": rivers_in_use(),
            "recent": _recent_records(request.user),
            "can_manage": request.user.is_manager,
        }
    )
    context["section_chart"] = json.dumps(stats.section_chart_data(context["cards"]), ensure_ascii=False)
    context["river_chart"] = json.dumps(stats.river_chart_data(context["by_river"]), ensure_ascii=False)
    context["year_chart"] = json.dumps(stats.year_chart_data(context["by_year"]), ensure_ascii=False)
    return render(request, "core/dashboard.html", context)


def _recent_records(user, limit: int = 6):
    items = []
    for key, section in SECTIONS.items():
        if not user.can_access(key):
            continue
        for record in section["model"].objects.order_by("-created_at")[:limit]:
            items.append({"section": section, "object": record})
    items.sort(key=lambda item: item["object"].created_at, reverse=True)
    return items[:10]


@login_required
def stats_page(request):
    year = (request.GET.get("year") or "").strip()
    river = (request.GET.get("river") or "").strip()
    context = stats.dashboard_context(request.user, year=year or None, river=river or None)
    context.update(
        {
            "page_title": "آمار و اطلاعات",
            "active_nav": "stats",
            "rivers": rivers_in_use(),
        }
    )
    context["section_chart"] = json.dumps(stats.section_chart_data(context["cards"]), ensure_ascii=False)
    context["river_chart"] = json.dumps(stats.river_chart_data(context["by_river"]), ensure_ascii=False)
    context["year_chart"] = json.dumps(stats.year_chart_data(context["by_year"]), ensure_ascii=False)
    return render(request, "core/stats.html", context)


@login_required
def search_page(request):
    form = ReportForm(request.GET or None)
    form.fields["section"].choices = (
        [("all", "همه بخش‌ها")] + list(SECTION_CHOICES) + [("persons", "اشخاص"), ("images", "تصاویر")]
    )
    filters = parse_filters(request.GET)
    results: list[dict] = []
    counts: dict[str, int] = {}
    searched = bool(has_filters(filters) or request.GET.get("section"))
    if searched:
        results, counts = search_records(request.user, filters)
    paginator = Paginator(results, settings.DEFAULT_PAGE_SIZE)
    page = paginator.get_page(request.GET.get("page"))
    for index, item in enumerate(page.object_list):
        item["object"]._row_number = page.start_index() + index
    section_map = {key: meta["title"] for key, meta in SECTIONS.items()}
    section_map.update({"persons": "اشخاص", "images": "تصاویر"})
    context = {
        "page_title": "جستجوی پیشرفته",
        "active_nav": "search",
        "form": form,
        "results": page.object_list,
        "page_obj": page,
        "counts": counts,
        "total": len(results),
        "filters": filters,
        "searched": searched,
        "show_module_filters": True,
        "section_map": section_map,
        "query_string": request.GET.urlencode(),
    }
    return render(request, "core/search.html", context)


@login_required
def reports_page(request):
    form = ReportForm(request.GET or None)
    filters = parse_filters(request.GET)
    sections = candidate_sections(request.user, filters)
    summary = []
    total = 0
    for section in sections:
        queryset = apply_filters(section["model"].objects.all(), section, filters)
        count = queryset.count()
        total += count
        summary.append({"section": section, "count": count})
    context = {
        "page_title": "گزارش‌گیری",
        "active_nav": "reports",
        "form": form,
        "summary": summary,
        "total": total,
        "query_string": request.GET.urlencode(),
        "filters": filters,
    }
    return render(request, "core/reports.html", context)


@login_required
def report_export(request):
    """خروجی اکسل بر اساس فیلترهای انتخابی (یک یا همه بخش‌ها)."""
    filters = parse_filters(request.GET)
    sections = candidate_sections(request.user, filters)
    if not sections:
        messages.error(request, "بخشی برای تهیه گزارش انتخاب نشده یا دسترسی ندارید.")
        return redirect("reports")

    sheets = []
    for section in sections:
        queryset = apply_filters(section["model"].objects.all(), section, filters).order_by("-date", "-id")
        records = list(queryset.select_related("created_by", "updated_by"))
        sheets.append(export_module.ExportSheet(title=section["title"], section=section, records=records))

    content = export_module.build_workbook(sheets, filters, request.user)
    total = sum(len(sheet.records) for sheet in sheets)
    log_action(
        request,
        AuditLog.Action.EXPORT,
        section=filters.get("section") or "all",
        description=f"خروجی اکسل گزارش با {to_persian_digits(total)} رکورد از {len(sheets)} بخش",
    )
    response = HttpResponse(
        content, content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    prefix = "report" if len(sheets) > 1 else sheets[0].section["key"]
    response["Content-Disposition"] = f'attachment; filename="{export_module.export_filename(prefix)}"'
    return response


@login_required
def global_search_redirect(request):
    """جستجوی سراسری سریع از داشبورد."""
    from urllib.parse import quote

    term = (request.GET.get("q") or "").strip()
    target = reverse("search")
    return redirect(f"{target}?q={quote(term)}" if term else target)


@manager_required
def audit_log(request):
    queryset = AuditLog.objects.select_related("user")
    action = request.GET.get("action", "")
    if action:
        queryset = queryset.filter(action=action)
    section = request.GET.get("section", "")
    if section:
        queryset = queryset.filter(section=section)
    paginator = Paginator(queryset, 30)
    page = paginator.get_page(request.GET.get("page"))
    context = {
        "page_title": "تاریخچه تغییرات",
        "active_nav": "audit",
        "page_obj": page,
        "actions": AuditLog.Action.choices,
        "sections": SECTION_CHOICES,
        "selected_action": action,
        "selected_section": section,
    }
    return render(request, "core/audit_log.html", context)


@manager_required
def backup_list(request):
    context = {
        "page_title": "پشتیبان‌گیری و بازیابی",
        "active_nav": "backup",
        "backups": backup_service.list_backups(),
        "upload_form": BackupUploadForm(),
        "max_size_mb": settings.MAX_ATTACHMENT_SIZE_MB,
    }
    return render(request, "core/backup.html", context)


@require_POST
@login_required
@manager_required
def backup_create(request):
    try:
        path = backup_service.create_backup(request.user, note=request.POST.get("note", ""))
    except Exception as exc:  # noqa: BLE001 - نمایش خطای عملیاتی به کاربر
        messages.error(request, f"تهیه نسخه پشتیبان ناموفق بود: {exc}")
    else:
        messages.success(request, f"نسخه پشتیبان «{path.name}» با موفقیت ساخته شد.")
    return redirect("backup_list")


@manager_required
def backup_download(request, name):
    try:
        path = backup_service.safe_backup_path(name)
    except (ValueError, FileNotFoundError):
        raise Http404("فایل پشتیبان یافت نشد.")
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)


@require_POST
@login_required
@manager_required
def backup_delete(request, name):
    try:
        backup_service.delete_backup(name)
    except (ValueError, FileNotFoundError):
        messages.error(request, "فایل پشتیبان یافت نشد.")
    else:
        messages.success(request, "فایل پشتیبان حذف شد.")
    return redirect("backup_list")


@require_POST
@login_required
@manager_required
def backup_restore(request):
    form = BackupUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        for error in form.errors.values():
            messages.error(request, " ".join(error))
        return redirect("backup_list")
    uploaded = form.cleaned_data["backup_file"]
    with tempfile.TemporaryDirectory() as tmp:
        destination = Path(tmp) / "restore.zip"
        with open(destination, "wb") as handle:
            for chunk in uploaded.chunks():
                handle.write(chunk)
        try:
            result = backup_service.restore_backup(destination, request.user)
        except Exception as exc:  # noqa: BLE001
            messages.error(request, f"بازیابی نسخه پشتیبان ناموفق بود: {exc}")
        else:
            counts = result["records"]
            total = sum(counts.values())
            messages.success(
                request,
                f"بازیابی با موفقیت انجام شد؛ {to_persian_digits(total)} رکورد و "
                f"{to_persian_digits(result['attachments'])} فایل پیوست بازیابی شد. "
                f"نسخه پشتیبان ایمنی: {result['safety_backup']}",
            )
    return redirect("backup_list")
