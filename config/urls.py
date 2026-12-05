"""مسیرهای اصلی سامانه."""
from django.contrib import admin
from django.urls import include, path

from apps.records import views as record_views

urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("", include("apps.core.urls")),
    path("", include("apps.accounts.urls")),
    path("records/", include("apps.records.urls")),
    path("attachments/<int:pk>/download/", record_views.attachment_download, name="attachment_download"),
]

admin.site.site_header = "مدیریت پیشرفته سامانه حریم‌بانی"
admin.site.site_title = "سامانه حریم‌بانی"
admin.site.index_title = "مدیریت داده‌های پایه"
