"""مدیریت کاربران در پنل پیشرفته جنگو."""
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "full_name", "role", "is_active", "is_staff")
    list_filter = ("role", "is_active", "allowed_sections")
    search_fields = ("username", "full_name")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("اطلاعات سازمانی", {"fields": ("full_name", "role", "phone", "allowed_sections", "can_edit")}),
    )
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ("اطلاعات سازمانی", {"fields": ("full_name", "role", "allowed_sections", "can_edit")}),
    )
