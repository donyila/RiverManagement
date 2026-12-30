"""مسیرهای بخش‌های اطلاعاتی، تصاویر و اشخاص."""
from django.urls import path

from . import images_views, persons_views, views

urlpatterns = [
    path("visit/extract-pdf/", views.visit_pdf_extract, name="visit_pdf_extract"),
    path("samab/extract-pdf/", views.samab_pdf_extract, name="samab_pdf_extract"),

    # ماژول تصاویر (پیش از مسیر عمومی بخش‌ها تا با <str:section> تداخل نکند)
    path("images/", images_views.images_list, name="images_list"),
    path("images/add/", images_views.images_create, name="images_create"),
    path("images/photo/<int:pk>/file/", images_views.photo_image, name="photo_image"),
    path("images/photo/<int:pk>/thumb/", images_views.photo_thumbnail, name="photo_thumbnail"),
    path("images/photo/<int:pk>/delete/", images_views.photo_delete, name="photo_delete"),
    path("images/<int:pk>/", images_views.images_detail, name="images_detail"),
    path("images/<int:pk>/edit/", images_views.images_update, name="images_update"),
    path("images/<int:pk>/delete/", images_views.images_delete, name="images_delete"),
    path("images/<int:pk>/zip/", images_views.images_zip, name="images_zip"),

    # ماژول اشخاص
    path("persons/", persons_views.persons_list, name="persons_list"),
    path("persons/add/", persons_views.person_create, name="person_create"),
    path("persons/search/", persons_views.person_search, name="person_search"),
    path("persons/merge/", persons_views.person_merge, name="person_merge"),
    path("persons/<int:pk>/", persons_views.persons_detail, name="persons_detail"),
    path("persons/<int:pk>/edit/", persons_views.person_update, name="person_update"),
    path("persons/<int:pk>/delete/", persons_views.person_delete, name="person_delete"),
    path("persons/<int:pk>/export/full/", persons_views.person_export_full, name="person_export_full"),
    path(
        "persons/<int:pk>/files/<int:file_pk>/download/",
        persons_views.person_file_download,
        name="person_file_download",
    ),
    path("persons/<int:pk>/export/<str:section>/", persons_views.person_export, name="person_export"),
    path("persons/<int:pk>/<str:section>/", persons_views.person_section, name="person_section"),

    path("<str:section>/", views.RecordListView.as_view(), name="record_list"),
    path("<str:section>/add/", views.RecordCreateView.as_view(), name="record_create"),
    path("<str:section>/export/", views.section_export, name="record_export"),
    path("<str:section>/<int:pk>/", views.RecordDetailView.as_view(), name="record_detail"),
    path("<str:section>/<int:pk>/edit/", views.RecordUpdateView.as_view(), name="record_update"),
    path("<str:section>/<int:pk>/delete/", views.RecordDeleteView.as_view(), name="record_delete"),
]
