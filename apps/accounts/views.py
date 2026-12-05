"""مدیریت کاربران و سطوح دسترسی."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.core.models import AuditLog, log_action

from .forms import PasswordResetByManagerForm, UserForm
from .models import User


def manager_required(request):
    if not request.user.is_manager:
        raise PermissionDenied("این بخش فقط برای مدیر سیستم قابل دسترسی است.")


def user_list(request):
    if not request.user.is_authenticated:
        return redirect("/login/")
    manager_required(request)
    query = (request.GET.get("q") or "").strip()
    users = User.objects.all().order_by("username")
    if query:
        users = users.filter(Q(username__icontains=query) | Q(full_name__icontains=query))
    return render(
        request,
        "accounts/user_list.html",
        {
            "page_title": "مدیریت کاربران",
            "active_nav": "users",
            "users": users,
            "q": query,
        },
    )


def user_create(request):
    if not request.user.is_authenticated:
        return redirect("/login/")
    manager_required(request)
    form = UserForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log_action(
            request,
            AuditLog.Action.CREATE,
            section="users",
            object_id=user.pk,
            object_repr=user.display_name,
            description=f"ایجاد کاربر با نقش {user.get_role_display()}",
        )
        messages.success(request, f"کاربر «{user.display_name}» با موفقیت ایجاد شد.")
        return redirect("user_list")
    return render(
        request,
        "accounts/user_form.html",
        {
            "page_title": "افزودن کاربر",
            "active_nav": "users",
            "form": form,
            "is_update": False,
        },
    )


def user_edit(request, pk):
    if not request.user.is_authenticated:
        return redirect("/login/")
    manager_required(request)
    user = get_object_or_404(User, pk=pk)
    form = UserForm(request.POST or None, instance=user)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log_action(
            request,
            AuditLog.Action.UPDATE,
            section="users",
            object_id=user.pk,
            object_repr=user.display_name,
            description="ویرایش اطلاعات کاربر",
        )
        messages.success(request, "اطلاعات کاربر به‌روزرسانی شد.")
        return redirect("user_list")
    return render(
        request,
        "accounts/user_form.html",
        {
            "page_title": "ویرایش کاربر",
            "active_nav": "users",
            "form": form,
            "is_update": True,
            "edited_user": user,
        },
    )


def user_password(request, pk):
    if not request.user.is_authenticated:
        return redirect("/login/")
    manager_required(request)
    user = get_object_or_404(User, pk=pk)
    form = PasswordResetByManagerForm(request.POST or None, user=user)
    if request.method == "POST" and form.is_valid():
        user.set_password(form.cleaned_data["password"])
        user.save(update_fields=["password"])
        log_action(
            request,
            AuditLog.Action.UPDATE,
            section="users",
            object_id=user.pk,
            object_repr=user.display_name,
            description="تغییر رمز عبور توسط مدیر سیستم",
        )
        messages.success(request, f"رمز عبور «{user.display_name}» تغییر کرد.")
        return redirect("user_list")
    return render(
        request,
        "accounts/password_form.html",
        {
            "page_title": "تغییر رمز عبور",
            "active_nav": "users",
            "form": form,
            "edited_user": user,
        },
    )


@require_POST
def user_toggle_active(request, pk):
    if not request.user.is_authenticated:
        return redirect("/login/")
    manager_required(request)
    user = get_object_or_404(User, pk=pk)
    if user.pk == request.user.pk:
        messages.error(request, "غیرفعال کردن حساب کاربری جاری امکان‌پذیر نیست.")
        return redirect("user_list")
    user.is_active = not user.is_active
    user.save(update_fields=["is_active"])
    log_action(
        request,
        AuditLog.Action.UPDATE,
        section="users",
        object_id=user.pk,
        object_repr=user.display_name,
        description="فعال" if user.is_active else "غیرفعال",
    )
    messages.success(
        request,
        f"حساب کاربری «{user.display_name}» {'فعال' if user.is_active else 'غیرفعال'} شد.",
    )
    return redirect("user_list")
