#!/usr/bin/env python
"""ابزار خط فرمان Django برای اجرای دستورات مدیریتی سامانه."""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Django یافت نشد. آیا محیط مجازی فعال شده و وابستگی‌ها نصب شده‌اند؟"
        ) from exc
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
