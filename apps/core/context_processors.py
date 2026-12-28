"""داده‌های مشترک قابل دسترس در همه قالب‌ها."""
from apps.records.registry import SECTIONS


def navigation(request):
    user = getattr(request, "user", None)
    sections = []
    if user is not None and user.is_authenticated:
        for key, section in SECTIONS.items():
            if user.can_access(key):
                sections.append(
                    {
                        "key": key,
                        "title": section["title"],
                        "icon": section["icon"],
                        "url_name": "record_list",
                    }
                )
    modules = []
    if user is not None and user.is_authenticated:
        for item in (
            {"key": "images", "title": "تصاویر", "icon": "images", "url_name": "images_list"},
            {"key": "persons", "title": "اشخاص", "icon": "people", "url_name": "persons_list"},
        ):
            if user.can_access(item["key"]):
                modules.append(item)
    return {
        "nav_sections": sections,
        "nav_modules": modules,
        "app_name": "سامانه مدیریت اطلاعات رودخانه‌ها و حریم‌بانی",
        "app_short": "حریم‌بانی رودخانه‌ها",
    }
