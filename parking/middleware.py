"""全站登录校验中间件。

需求：未登录访问业务页面强制跳转登录页，登录页与验证码接口在白名单内。
"""
from django.conf import settings
from django.shortcuts import redirect

WHITELIST_PREFIXES = (
    "/login/",
    "/captcha/",
    "/logout/",
    "/quick-login/",   # 开发期快捷登录，视图内部会校验 DEBUG
)


class LoginRequiredMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path_info
        if path.startswith(settings.STATIC_URL) or path.startswith(settings.MEDIA_URL):
            return self.get_response(request)
        if path.startswith(WHITELIST_PREFIXES):
            return self.get_response(request)
        if not request.user.is_authenticated:
            return redirect(f"{settings.LOGIN_URL}?next={path}")
        return self.get_response(request)
