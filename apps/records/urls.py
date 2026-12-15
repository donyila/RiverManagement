"""مسیرهای بخش‌های اطلاعاتی."""
from django.urls import path

from . import views

urlpatterns = [
    path("visit/extract-pdf/", views.visit_pdf_extract, name="visit_pdf_extract"),
    path("samab/extract-pdf/", views.samab_pdf_extract, name="samab_pdf_extract"),
    path("<str:section>/", views.RecordListView.as_view(), name="record_list"),
    path("<str:section>/add/", views.RecordCreateView.as_view(), name="record_create"),
    path("<str:section>/export/", views.section_export, name="record_export"),
    path("<str:section>/<int:pk>/", views.RecordDetailView.as_view(), name="record_detail"),
    path("<str:section>/<int:pk>/edit/", views.RecordUpdateView.as_view(), name="record_update"),
    path("<str:section>/<int:pk>/delete/", views.RecordDeleteView.as_view(), name="record_delete"),
]
