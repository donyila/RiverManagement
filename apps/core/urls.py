"""مسیرهای داشبورد، آمار، جستجو، گزارش، تاریخچه و پشتیبان‌گیری."""
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("stats/", views.stats_page, name="stats"),
    path("search/", views.search_page, name="search"),
    path("search/quick/", views.global_search_redirect, name="quick_search"),
    path("reports/", views.reports_page, name="reports"),
    path("reports/export/", views.report_export, name="report_export"),
    path("audit/", views.audit_log, name="audit_log"),
    path("backup/", views.backup_list, name="backup_list"),
    path("backup/create/", views.backup_create, name="backup_create"),
    path("backup/upload-restore/", views.backup_restore, name="backup_restore"),
    path("backup/<str:name>/download/", views.backup_download, name="backup_download"),
    path("backup/<str:name>/delete/", views.backup_delete, name="backup_delete"),
]
