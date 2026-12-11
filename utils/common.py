"""统一响应约定。

所有 Ajax 接口统一返回 {"status": true/false, "data": ..., "error": ...}，
业务错误一律 HTTP 200 + status=false，前端永远拿不到 500。
"""
from django.core.paginator import EmptyPage, PageNotAnInteger, Paginator
from django.http import JsonResponse


def ok(data=None):
    return JsonResponse({"status": True, "data": data, "error": None})


def fail(error, errors=None):
    return JsonResponse({"status": False, "data": None, "error": error, "errors": errors or {}})


def paginate(queryset, page_no, per_page=10):
    paginator = Paginator(queryset, per_page)
    try:
        page = paginator.page(page_no)
    except PageNotAnInteger:
        page = paginator.page(1)
    except EmptyPage:
        page = paginator.page(paginator.num_pages) if paginator.num_pages else paginator.page(1)
    return page, paginator


def pagination_payload(page, paginator, extra=None):
    payload = {
        "page": page.number,
        "pages": paginator.num_pages,
        "total": paginator.count,
        "has_next": page.has_next(),
        "has_prev": page.has_previous(),
    }
    if extra:
        payload.update(extra)
    return payload
