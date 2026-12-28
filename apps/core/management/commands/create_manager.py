"""ساخت یا به‌روزرسانی حساب مدیر سیستم."""
from getpass import getpass

from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import User
from apps.records.registry import SECTIONS


class Command(BaseCommand):
    help = "ایجاد (یا به‌روزرسانی) حساب مدیر سیستم برای ورود به سامانه"

    def add_arguments(self, parser):
        parser.add_argument("--username", default="admin", help="نام کاربری مدیر سیستم")
        parser.add_argument("--password", help="رمز عبور (در صورت عدم ذکر، پرسیده می‌شود)")
        parser.add_argument("--full-name", default="مدیر سیستم", help="نام و نام خانوادگی")
        parser.add_argument("--noinput", action="store_true", help="بدون پرسش تعاملی")

    def handle(self, *args, **options):
        username = (options["username"] or "").strip()
        if not username:
            raise CommandError("نام کاربری الزامی است.")
        password = options["password"]
        if not password:
            if options["noinput"]:
                raise CommandError("در حالت noinput باید رمز عبور با --password داده شود.")
            password = getpass("رمز عبور مدیر سیستم: ")
            confirm = getpass("تکرار رمز عبور: ")
            if password != confirm:
                raise CommandError("رمز عبور و تکرار آن یکسان نیست.")
        if len(password) < 8:
            raise CommandError("رمز عبور باید حداقل ۸ نویسه باشد.")

        user, created = User.objects.get_or_create(username=username)
        user.full_name = options["full_name"] or user.full_name or "مدیر سیستم"
        user.role = User.Role.MANAGER
        user.is_staff = True
        user.is_superuser = True
        user.is_active = True
        from apps.records.registry import ALL_ACCESS_KEYS

        user.allowed_sections = list(ALL_ACCESS_KEYS)
        user.can_edit = True
        user.set_password(password)
        user.save()

        action = "ایجاد شد" if created else "به‌روزرسانی شد"
        self.stdout.write(self.style.SUCCESS(f"حساب مدیر سیستم «{username}» با موفقیت {action}."))
