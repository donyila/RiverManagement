"""تست‌های ورود، مدیریت کاربران و سطوح دسترسی."""
from django.test import TestCase
from django.urls import reverse

from .models import User


class UserManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.manager = User.objects.create_user(
            username="admin1", password="AdminPass123", role=User.Role.MANAGER, full_name="مدیر"
        )
        cls.user = User.objects.create_user(
            username="user1", password="UserPass123", role=User.Role.USER, allowed_sections=["visit"]
        )

    def test_login_with_username_and_password(self):
        response = self.client.post(reverse("login"), {"username": "admin1", "password": "AdminPass123"})
        self.assertEqual(response.status_code, 302)

    def test_login_error_message_is_persian(self):
        response = self.client.post(reverse("login"), {"username": "admin1", "password": "wrong"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "نام کاربری یا رمز عبور اشتباه است")

    def test_manager_can_create_user_with_sections(self):
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("user_create"),
            {
                "username": "newuser",
                "full_name": "کاربر جدید",
                "role": "user",
                "phone": "09120000000",
                "password": "StrongPass123",
                "password_confirm": "StrongPass123",
                "allowed_sections": ["visit", "inquiry"],
                "can_edit": "on",
                "is_active": "on",
            },
        )
        self.assertEqual(response.status_code, 302)
        created = User.objects.get(username="newuser")
        self.assertEqual(sorted(created.allowed_sections), ["inquiry", "visit"])
        self.assertTrue(created.check_password("StrongPass123"))
        self.assertTrue(created.can_access("visit"))
        self.assertFalse(created.can_access("release"))

    def test_normal_user_cannot_manage_users(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("user_list")).status_code, 403)

    def test_password_change_by_manager(self):
        self.client.force_login(self.manager)
        response = self.client.post(
            reverse("user_password", args=[self.user.pk]),
            {"password": "AnotherPass123", "password_confirm": "AnotherPass123"},
        )
        self.assertEqual(response.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("AnotherPass123"))

    def test_deactivated_user_cannot_login(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        response = self.client.post(reverse("login"), {"username": "user1", "password": "UserPass123"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "غیرفعال")
