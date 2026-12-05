"""ثبت مدل‌ها در پنل مدیریت پیشرفته جنگو."""
from django.contrib import admin

from .models import Announcement, Attachment, Inquiry, Judicial, Release, Samab, Visit


class AttachmentInline(admin.TabularInline):
    model = Attachment
    extra = 0
    readonly_fields = ("original_name", "size", "uploaded_by", "uploaded_at", "content_type", "object_id")


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("violator_name", "date", "river", "violation_type", "archive_no")
    search_fields = ("violator_name", "river", "region", "archive_no")
    list_filter = ("river", "violation_type")


@admin.register(Visit)
class VisitAdmin(admin.ModelAdmin):
    list_display = ("visit_location", "date", "river", "inspector_name", "driver_name")
    search_fields = ("visit_location", "river", "inspector_name")
    list_filter = ("river",)


@admin.register(Inquiry)
class InquiryAdmin(admin.ModelAdmin):
    list_display = ("applicant_name", "date", "river", "reference_authority", "samir_registered")
    search_fields = ("applicant_name", "river", "reference_authority")
    list_filter = ("river", "samir_registered")


@admin.register(Samab)
class SamabAdmin(admin.ModelAdmin):
    list_display = ("applicant_name", "date", "river", "subscription_no", "opinion_no")
    search_fields = ("applicant_name", "river", "opinion_no")
    list_filter = ("river",)


@admin.register(Judicial)
class JudicialAdmin(admin.ModelAdmin):
    list_display = ("violator_name", "date", "river", "violation_type", "last_status")
    search_fields = ("violator_name", "river", "last_status")
    list_filter = ("river", "violation_type")


@admin.register(Release)
class ReleaseAdmin(admin.ModelAdmin):
    list_display = ("violator_name", "date", "river", "violation_type", "released_area")
    search_fields = ("violator_name", "river", "region")
    list_filter = ("river", "violation_type")


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ("original_name", "content_type", "object_id", "size", "uploaded_by", "uploaded_at")
    search_fields = ("original_name",)
    readonly_fields = ("uploaded_at",)
