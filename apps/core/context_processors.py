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
    return {
        "nav_sections": sections,
        "app_name": "سامانه مدیریت اطلاعات رودخانه‌ها و حریم‌بانی",
        "app_short": "حریم‌بانی رودخانه‌ها",
    }
