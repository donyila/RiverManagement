"""ثبت رویداد ورود کاربران در تاریخچه سامانه."""
from .models import AuditLog


class LoginActivityMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        previous_user = getattr(request, "_cached_previous_user", None)
        if not hasattr(request, "_login_activity_installed"):
            request._login_activity_installed = True
            user = getattr(request, "user", None)
            if user is not None and user.is_authenticated:
                if request.session.get("_audit_user_id") != user.pk:
                    request.session["_audit_user_id"] = user.pk
                    AuditLog.objects.create(
                        user=user,
                        action=AuditLog.Action.LOGIN,
                        description="ورود به سامانه",
                        ip_address=(request.META.get("REMOTE_ADDR") or None),
                    )
            elif request.session.get("_audit_user_id"):
                request.session.pop("_audit_user_id", None)
        return self.get_response(request)
