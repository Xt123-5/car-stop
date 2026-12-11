"""模板上下文：导航状态与常量。"""
from django.conf import settings


def nav_context(request):
    return {
        "SYSTEM_NAME": "智慧停车管理系统",
        "PLATE_THRESHOLD": settings.PLATE_CONFIDENCE_THRESHOLD,
        "IDEMPOTENT_WINDOW": settings.IDEMPOTENT_WINDOW_SECONDS,
        "QUICK_LOGIN_ENABLED": settings.DEBUG,
    }
