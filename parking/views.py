"""业务视图。

铁律：视图层只做编排 —— 取参数 → 调领域函数 → 落库 → 返回 JSON。
计费规则、识别阈值、幂等窗口全部来自配置或数据库，这里不写死任何业务参数。
"""
import os
import random
import uuid
from datetime import date, datetime, time, timedelta
from urllib.parse import urlencode
from io import BytesIO

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.views.decorators.http import require_GET, require_POST

from utils import billing, excel
from utils import spaces as space_utils
from utils.common import fail, ok, paginate, pagination_payload
from utils.plate import engine_status, recognize

from .forms import LaneForm, MonthlyCardForm, VehicleForm, is_valid_plate, normalize_plate
from .models import (
    Anomaly, BillingRule, Lane, MonthlyCard, OperationLog, ParkingLot,
    ParkingRecord, ParkingSpace, PassageEvent, Vehicle,
)

# ------------------------------------------------------------------ 通用小工具


def _log(user, action, target="", detail=""):
    OperationLog.objects.create(operator=user if getattr(user, "is_authenticated", False) else None,
                                action=action, target=target, detail=detail)


def _anomaly(type_, plate, description, record=None, dedupe_minutes=10):
    """写异常台账。同车牌同类型 10 分钟内只记一次，避免刷屏。"""
    now = datetime.now()
    exists = Anomaly.objects.filter(
        plate=plate, anomaly_type=type_, status=Anomaly.STATUS_OPEN,
        created_at__gte=now - timedelta(minutes=dedupe_minutes),
    ).exists()
    if exists:
        return None
    return Anomaly.objects.create(anomaly_type=type_, plate=plate, description=description, record=record)


def _form_errors(form):
    out = {}
    for field, errors in form.errors.get_json_data().items():
        out[field] = [item["message"] for item in errors]
    return out


def _payload(rec: ParkingRecord):
    return {
        "id": rec.id,
        "plate": rec.plate,
        "status": rec.status,
        "status_label": rec.get_status_display(),
        "entry_time": rec.entry_time.strftime("%Y-%m-%d %H:%M:%S") if rec.entry_time else "",
        "exit_time": rec.exit_time.strftime("%Y-%m-%d %H:%M:%S") if rec.exit_time else "",
        "duration_minutes": rec.duration_minutes,
        "base_amount": str(rec.base_amount),
        "discount_amount": str(rec.discount_amount),
        "payable_amount": str(rec.payable_amount),
        "paid_amount": str(rec.paid_amount),
        "billing_detail": rec.billing_detail,
        "entry_image": rec.entry_image.url if rec.entry_image else "",
        "exit_image": rec.exit_image.url if rec.exit_image else "",
        "confidence": round(rec.confidence, 4),
        "source": rec.get_source_display(),
        "operator": rec.operator.username if rec.operator else "",
    }


def _active_rule():
    return BillingRule.objects.filter(is_active=True).order_by("-created_at").first()


def _settle(record: ParkingRecord, lane, image_path: str, now: datetime, user):
    """出场结算：配对 → 算时长 → 计费 → 落四金额 → 改状态。"""
    rule = _active_rule()
    if rule is None:
        raise ValueError("没有启用的计费规则，请先在后台配置")

    card = None
    vehicle = record.vehicle
    if vehicle is None:
        vehicle = Vehicle.objects.filter(plate=record.plate).first()
        if vehicle:
            record.vehicle = vehicle
    if vehicle:
        card = vehicle.active_card(record.entry_time.date())

    bill = billing.calculate(record.entry_time, now, rule, card=card)

    record.exit_time = now
    record.lane_out = lane
    if image_path:
        record.exit_image = image_path
    record.duration_minutes = bill.minutes
    record.base_amount = bill.base_amount
    record.payable_amount = bill.payable
    record.billing_detail = bill.detail_text
    record.operator_out = user

    if bill.is_monthly:
        record.status = ParkingRecord.STATUS_MONTHLY
        record.paid_amount = 0
    elif bill.payable == 0:
        record.status = ParkingRecord.STATUS_FREE
        record.paid_amount = 0
    else:
        record.status = ParkingRecord.STATUS_UNPAID

    record.save()
    space_utils.release(record)  # 出场即释放车位，车位图不会留鬼影
    _log(user, "出场结算", record.plate,
         f"时长 {bill.minutes} 分钟，应收 {bill.payable} 元，状态 {record.get_status_display()}")
    return record


# ------------------------------------------------------------------ 认证


def captcha_code(request):
    code = "".join(random.sample("3456789ABCDEFGHJKLMNPQRSTUVWXY", 4))
    request.session["captcha"] = code
    return code


def captcha_image(request):
    from PIL import Image, ImageDraw, ImageFont

    width, height = 120, 40
    image = Image.new("RGB", (width, height), (247, 250, 252))
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 26)
    except Exception:
        font = ImageFont.load_default()

    code = captcha_code(request)
    for idx, ch in enumerate(code):
        draw.text((10 + idx * 26, 6 + random.randint(-2, 2)), ch, font=font,
                  fill=(random.randint(15, 70), random.randint(60, 110), random.randint(80, 130)))
    for _ in range(5):
        draw.line(
            [(random.randint(0, width), random.randint(0, height)),
             (random.randint(0, width), random.randint(0, height))],
            fill=(200, 210, 220), width=1,
        )
    stream = BytesIO()
    image.save(stream, format="PNG")
    return HttpResponse(stream.getvalue(), content_type="image/png")


def login_view(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    error = ""
    username = ""
    if request.method == "POST":
        username = (request.POST.get("username") or "").strip()
        password = request.POST.get("password") or ""
        code = (request.POST.get("captcha") or "").strip().upper()
        expected = (request.session.get("captcha") or "").upper()
        if not code or code != expected:
            error = "验证码不正确"
        else:
            user = authenticate(request, username=username, password=password)
            if user is None:
                error = "用户名或密码错误"
            elif not user.is_active:
                error = "该账号已被禁用"
            else:
                login(request, user)
                _log(user, "登录", username, "登录成功")
                nxt = request.GET.get("next") or request.POST.get("next") or "/"
                return redirect(nxt)
        request.session.pop("captcha", None)

    return render(request, "login.html", {"error": error, "username": username})


def quick_login(request, username):
    """开发期快捷登录：访问 /quick-login/<username>/ 直接以该账号进入系统。

    跳过表单与验证码，只用于演示时在管理员、收费员之间来回切换；
    仅在 DEBUG=True 时可用，部署到正式环境会自动 404。
    """
    if not settings.DEBUG:
        raise Http404("快捷登录仅在开发模式可用")

    user = User.objects.filter(username=username, is_active=True).first()
    if user is None:
        raise Http404("账号不存在：%s" % username)

    if request.user.is_authenticated:
        logout(request)
    login(request, user)
    _log(user, "登录", user.username, "快捷登录")
    return redirect(request.GET.get("next") or "dashboard")


def logout_view(request):
    if request.user.is_authenticated:
        _log(request.user, "注销", request.user.username, "")
        logout(request)
    return redirect("login")


# ------------------------------------------------------------------ 看板


def _stats_payload():
    today = date.today()
    day_start = datetime.combine(today, time.min)
    day_end = datetime.combine(today, time.max)

    records = ParkingRecord.objects.all()
    today_in = records.filter(entry_time__range=(day_start, day_end)).count()
    today_out = records.filter(exit_time__range=(day_start, day_end)).count()
    in_now = records.filter(status=ParkingRecord.STATUS_IN).count()

    lot = ParkingLot.objects.first()
    total_spaces = lot.total_spaces if lot else 0
    occupancy = round(in_now / total_spaces * 100, 1) if total_spaces else 0

    revenue = records.filter(status=ParkingRecord.STATUS_PAID, paid_at__range=(day_start, day_end)) \
        .aggregate(total=Sum("paid_amount"))["total"] or 0
    open_anomalies = Anomaly.objects.filter(status=Anomaly.STATUS_OPEN).count()

    days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    trend_labels, trend_values = [], []
    for d in days:
        trend_labels.append(f"{d:%m-%d}")
        amount = records.filter(status=ParkingRecord.STATUS_PAID, paid_at__date=d) \
            .aggregate(total=Sum("paid_amount"))["total"] or 0
        trend_values.append(float(amount))

    since = datetime.combine(today - timedelta(days=30), time.min)
    type_labels, type_values = [], []
    type_map = dict(Vehicle.CAR_TYPES)
    rows = records.filter(entry_time__gte=since).values("vehicle__car_type").annotate(c=Count("id"))
    for row in rows:
        type_labels.append(type_map.get(row["vehicle__car_type"], "临停未建档"))
        type_values.append(row["c"])

    hourly = [0] * 24
    for entry in records.filter(entry_time__range=(day_start, day_end)).values_list("entry_time", flat=True):
        hourly[entry.hour] += 1

    return {
        "cards": {
            "today_in": today_in,
            "today_out": today_out,
            "in_now": in_now,
            "total_spaces": total_spaces,
            "occupancy": occupancy,
            "revenue": float(revenue),
            "open_anomalies": open_anomalies,
        },
        "trend": {"labels": trend_labels, "values": trend_values},
        "types": {"labels": type_labels, "values": type_values},
        "hourly": {"labels": [f"{h:02d}" for h in range(24)], "values": hourly},
        "rule_text": (_active_rule().as_text() if _active_rule() else "未配置计费规则"),
    }


def dashboard(request):
    return render(request, "dashboard.html", {"stats": _stats_payload()})


@require_GET
def api_stats(request):
    return ok(_stats_payload())


# ------------------------------------------------------------------ 车辆档案


def _vehicle_table(request):
    q = (request.GET.get("q") or request.POST.get("q") or "").strip()
    page_no = request.GET.get("page") or request.POST.get("page") or 1
    queryset = Vehicle.objects.all()
    if q:
        queryset = queryset.filter(plate__icontains=q) | queryset.filter(owner__icontains=q) | queryset.filter(phone__icontains=q)
        queryset = queryset.distinct()
    page, paginator = paginate(queryset.order_by("-created_at"), page_no, 10)
    html = render_to_string(
        "parking/_vehicle_table.html",
        {"page_obj": page, "paginator": paginator, "q": q},
        request=request,
    )
    return html, q, page.number


def vehicle_list(request):
    html, q, page_no = _vehicle_table(request)
    return render(request, "parking/vehicle_list.html", {
        "table_html": html, "q": q, "page_no": page_no,
        "car_types": Vehicle.CAR_TYPES,
    })


@require_POST
def vehicle_save(request):
    pk = request.POST.get("id")
    instance = Vehicle.objects.filter(pk=pk).first() if pk else None
    form = VehicleForm(request.POST, request.FILES, instance=instance)
    if not form.is_valid():
        return fail("表单校验未通过", _form_errors(form))

    vehicle = form.save()
    _log(request.user, "编辑车辆" if instance else "新增车辆", vehicle.plate,
         f"车主 {vehicle.owner}，车型 {vehicle.get_car_type_display()}")
    html, q, page_no = _vehicle_table(request)
    return ok({"table_html": html, "vehicle": {"id": vehicle.id, "plate": vehicle.plate}})


@require_POST
def vehicle_delete(request):
    pk = request.POST.get("id")
    vehicle = Vehicle.objects.filter(pk=pk).first()
    if not vehicle:
        return fail("车辆不存在")
    plate = vehicle.plate
    if vehicle.records.filter(status=ParkingRecord.STATUS_IN).exists():
        return fail("该车辆仍在场，不能删除档案")
    vehicle.delete()
    _log(request.user, "删除车辆", plate, "删除车辆档案")
    html, q, page_no = _vehicle_table(request)
    return ok({"table_html": html})


# ------------------------------------------------------------------ 车道


def _lane_queryset():
    """车道 + 通行量。两个反向外键一起 Count 必须 distinct，
    否则两条 JOIN 会互相放大，把 3 次通行算成 9 次。"""
    today = date.today()
    return (
        Lane.objects.select_related("lot")
        .annotate(
            in_total=Count("records_in", distinct=True),
            out_total=Count("records_out", distinct=True),
            in_today=Count("records_in", filter=Q(records_in__entry_time__date=today), distinct=True),
            out_today=Count("records_out", filter=Q(records_out__exit_time__date=today), distinct=True),
        )
        .order_by("direction", "code")
    )


def _lane_table_html(request):
    lanes = list(_lane_queryset())
    html = render_to_string("parking/_lane_table.html", {"lanes": lanes}, request=request)
    return html, lanes


def _lane_guard_disable(lane):
    """某方向的最后一条启用车道不许关：关掉现场就彻底瘫痪，这是硬约束。"""
    if not lane.enabled:
        return None
    if Lane.objects.filter(direction=lane.direction, enabled=True).exclude(pk=lane.pk).exists():
        return None
    verb = "进场" if lane.direction == Lane.IN else "出场"
    return f"这是唯一启用的{lane.get_direction_display()}车道，关掉后所有车辆都无法{verb}"


def lane_list(request):
    html, lanes = _lane_table_html(request)
    return render(request, "parking/lane_list.html", {
        "table_html": html,
        "stats": {
            "total": len(lanes),
            "in": sum(1 for x in lanes if x.direction == Lane.IN),
            "out": sum(1 for x in lanes if x.direction == Lane.OUT),
            "off": sum(1 for x in lanes if not x.enabled),
        },
        "lots": ParkingLot.objects.all(),
        "directions": Lane.DIRECTION_CHOICES,
    })


@require_POST
def lane_save(request):
    pk = request.POST.get("id")
    lane = Lane.objects.filter(pk=pk).first() if pk else None
    form = LaneForm(request.POST, instance=lane)
    if not form.is_valid():
        return fail("表单校验未通过", _form_errors(form))

    direction = form.cleaned_data["direction"]
    if lane is not None and lane.direction != direction:
        if lane.records_in.exists() or lane.records_out.exists():
            return fail("该车道已有通行流水，改方向会让历史台账自相矛盾。请新建一条车道，再把这条停用。")

    obj = form.save()
    _log(request.user, "编辑车道" if lane else "新增车道", obj.code,
         f"{obj.get_direction_display()} · {obj.name} · {obj.lot.name}")
    html, _ = _lane_table_html(request)
    return ok({"table_html": html, "lane": {"id": obj.id, "code": obj.code}})


@require_POST
def lane_toggle(request):
    lane = Lane.objects.filter(pk=request.POST.get("id")).first()
    if lane is None:
        return fail("车道不存在")
    guard = _lane_guard_disable(lane)
    if guard:
        return fail(guard)
    lane.enabled = not lane.enabled
    lane.save(update_fields=["enabled"])
    _log(request.user, "启用车道" if lane.enabled else "停用车道", lane.code,
         f"{lane.get_direction_display()} · {lane.name}")
    html, _ = _lane_table_html(request)
    return ok({"table_html": html, "enabled": lane.enabled, "code": lane.code})


@require_POST
def lane_delete(request):
    lane = Lane.objects.filter(pk=request.POST.get("id")).first()
    if lane is None:
        return fail("车道不存在")
    if lane.records_in.exists() or lane.records_out.exists():
        return fail("该车道已有通行流水，删除会让历史记录失去车道追溯。请改为停用。")
    guard = _lane_guard_disable(lane)
    if guard:
        return fail(guard)
    code = lane.code
    lane.delete()
    _log(request.user, "删除车道", code, "该车道从未产生通行流水，允许物理删除")
    html, _ = _lane_table_html(request)
    return ok({"table_html": html})


# ------------------------------------------------------------------ 月卡


def card_list(request):
    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()
    page_no = request.GET.get("page") or 1

    queryset = MonthlyCard.objects.select_related("vehicle")
    if q:
        queryset = queryset.filter(vehicle__plate__icontains=q) | queryset.filter(card_no__icontains=q)
    if status:
        queryset = queryset.filter(status=status)

    page, paginator = paginate(queryset.order_by("-created_at"), page_no, 10)
    return render(request, "parking/card_list.html", {
        "page_obj": page, "paginator": paginator, "q": q, "status": status,
        "querystring": urlencode({k: v for k, v in {"q": q, "status": status}.items() if v}),
        "status_choices": MonthlyCard.STATUS_CHOICES,
        "type_choices": MonthlyCard.TYPE_CHOICES,
        "vehicles": Vehicle.objects.order_by("plate"),
    })


@require_POST
def card_save(request):
    form = MonthlyCardForm(request.POST)
    if not form.is_valid():
        return fail("表单校验未通过", _form_errors(form))
    card = form.save(commit=False)
    if not card.card_no:
        card.card_no = f"MC{datetime.now():%y%m%d%H%M%S%f}"
    card.save()
    _log(request.user, "新增月卡", card.vehicle.plate,
         f"{card.get_card_type_display()} {card.start_date} ~ {card.end_date}，金额 {card.amount}")
    return ok({"id": card.id})


@require_POST
def card_import(request):
    file = request.FILES.get("file")
    if not file:
        return fail("请选择要导入的 Excel 文件")
    if not file.name.lower().endswith((".xlsx", ".xlsm")):
        return fail("只支持 .xlsx 文件")
    try:
        created, skipped, auto_plates, errors = excel.import_cards(file)
    except Exception as exc:
        return fail(f"导入失败：{exc}")
    _log(
        request.user,
        "导入月卡",
        file.name,
        f"成功 {created} 条，跳过 {skipped} 条，自动建档 {len(auto_plates)} 台，错误 {len(errors)} 条",
    )
    return ok({
        "created": created,
        "skipped": skipped,
        "auto_created": len(auto_plates),
        "auto_plates": auto_plates[:20],
        "errors": errors[:20],
    })


@require_GET
def card_template_download(request):
    stream = excel.card_template()
    response = FileResponse(stream, as_attachment=True, filename="monthly_card_template.xlsx")
    response["Content-Disposition"] = (
        "attachment; filename=monthly_card_template.xlsx; "
        "filename*=UTF-8''%E6%9C%88%E5%8D%A1%E5%AF%BC%E5%85%A5%E6%A8%A1%E5%9D%97.xlsx"
    )
    return response


# ------------------------------------------------------------------ 进出场


def _lane_context(direction):
    lanes = Lane.objects.filter(direction=direction, enabled=True).select_related("lot")
    return lanes


def entry_page(request):
    return render(request, "parking/entry.html", {
        "lanes": _lane_context(Lane.IN),
        "engine": engine_status(),
        "recent": ParkingRecord.objects.filter(status=ParkingRecord.STATUS_IN).order_by("-entry_time")[:8],
    })


def exit_page(request):
    return render(request, "parking/exit.html", {
        "lanes": _lane_context(Lane.OUT),
        "engine": engine_status(),
    })


@require_GET
def api_engine_status(request):
    return ok(engine_status())


@require_POST
def api_recognize(request):
    upload = request.FILES.get("image")
    lane_id = request.POST.get("lane_id")
    if not upload:
        return fail("没有收到抓拍图片")
    if upload.size > 8 * 1024 * 1024:
        return fail("图片超过 8MB，请压缩后再上传")

    ext = os.path.splitext(upload.name)[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".bmp", ".webp"):
        ext = ".jpg"
    relative = f"captures/{datetime.now():%Y%m%d}/{uuid.uuid4().hex}{ext}"
    saved_name = default_storage.save(relative, upload)
    absolute = os.path.join(settings.MEDIA_ROOT, saved_name)

    result = recognize(absolute)
    data = result.as_dict()
    data["image_url"] = settings.MEDIA_URL + saved_name
    data["image_path"] = saved_name
    data["lane_id"] = lane_id
    return ok(data)


@require_POST
def api_passage(request):
    """一次通行的唯一入口：车道定方向，台账验状态，时间窗去重。"""
    plate = normalize_plate(request.POST.get("plate"))
    lane_id = request.POST.get("lane_id")
    image_path = request.POST.get("image_path") or ""
    confidence = float(request.POST.get("confidence") or 0)
    source = request.POST.get("source") or ParkingRecord.SOURCE_AUTO

    if not is_valid_plate(plate):
        return fail("车牌格式不正确，请核对后重试")

    lane = Lane.objects.filter(pk=lane_id, enabled=True).select_related("lot").first()
    if lane is None:
        return fail("车道不存在或已停用")

    now = datetime.now()
    bucket = int(now.timestamp() // 60)
    window = settings.IDEMPOTENT_WINDOW_SECONDS

    with transaction.atomic():
        event, created = PassageEvent.objects.get_or_create(
            plate=plate, lane=lane, direction=lane.direction, bucket=bucket,
            defaults={"operator": request.user if request.user.is_authenticated else None},
        )
        if not created:
            rec = event.record
            return ok({
                "action": "IDEMPOTENT",
                "message": "60 秒内同一车道重复提交，已返回上次结果，未重复建单",
                "record": _payload(rec) if rec else None,
            })

        open_record = (
            ParkingRecord.objects.select_related("vehicle")
            .filter(plate=plate, status=ParkingRecord.STATUS_IN)
            .order_by("-entry_time")
            .first()
        )

        # ---------------- 入场方向
        if lane.direction == Lane.IN:
            if open_record is not None:
                elapsed = (now - open_record.entry_time).total_seconds()
                if elapsed <= window:
                    event.record = open_record
                    event.save(update_fields=["record"])
                    return ok({
                        "action": "IDEMPOTENT",
                        "message": "该车刚已进场，同一次通行重复抓拍，未重复建单",
                        "record": _payload(open_record),
                    })
                _anomaly(Anomaly.DUP_ENTRY, plate,
                         f"该车 {open_record.entry_time:%Y-%m-%d %H:%M} 已入场且仍在场，再次进场被拦截",
                         record=open_record)
                return ok({
                    "action": "DUP_ENTRY",
                    "message": "该车存在未结束的入场记录，已写入异常台账，请人工处理",
                    "record": _payload(open_record),
                })

            in_count = ParkingRecord.objects.filter(status=ParkingRecord.STATUS_IN).count()
            total = lane.lot.total_spaces
            if total and in_count >= total:
                _anomaly(Anomaly.LOT_FULL, plate, f"车位已满（在场 {in_count} / 总车位 {total}），拒绝入场")
                return ok({
                    "action": "LOT_FULL",
                    "message": f"车位已满（{in_count}/{total}），已记异常并拒绝入场",
                })

            vehicle = Vehicle.objects.filter(plate=plate).first()
            card = vehicle.active_card(now.date()) if vehicle else None
            record = ParkingRecord.objects.create(
                plate=plate, vehicle=vehicle, lane_in=lane, entry_time=now,
                entry_image=image_path, confidence=confidence, source=source,
                operator=request.user if request.user.is_authenticated else None,
                status=ParkingRecord.STATUS_IN,
            )
            space = space_utils.allocate(lane.lot, record)
            event.record = record
            event.save(update_fields=["record"])
            _log(request.user, "进场", plate,
                 f"车道 {lane.code}，{'月卡用户' if card else '临停'}，来源 {record.get_source_display()}"
                 + (f"，落位 {space.code}" if space else ""))
            if 0 < confidence < settings.PLATE_CONFIDENCE_THRESHOLD:
                _anomaly(Anomaly.LOW_CONF, plate,
                         f"识别置信度 {confidence:.2f} 低于阈值 {settings.PLATE_CONFIDENCE_THRESHOLD:.2f}，人工确认后放行",
                         record=record)
            return ok({
                "action": "ENTRY",
                "message": "进场成功，已生成在场记录",
                "record": _payload(record),
                "space": space.code if space else "",
                "billing_type": "月卡/年卡" if card else "临停",
                "card": (f"{card.get_card_type_display()} 至 {card.end_date}" if card else ""),
            })

        # ---------------- 出场方向
        if open_record is None:
            _anomaly(Anomaly.NO_ENTRY, plate, "出口识别到车辆，但没有未结束的入场记录，需人工补录后结算")
            return ok({
                "action": "NO_ENTRY",
                "message": "无入场记录，请补录入场时间后结算",
                "plate": plate,
                "lane_id": lane.id,
            })

        try:
            record = _settle(open_record, lane, image_path, now, request.user)
        except ValueError as exc:
            return fail(str(exc))

        event.record = record
        event.save(update_fields=["record"])
        return ok({
            "action": "EXIT",
            "message": "出场结算完成",
            "record": _payload(record),
        })


@require_POST
def api_pay(request):
    record_id = request.POST.get("id")
    method = request.POST.get("method") or "现金"
    record = ParkingRecord.objects.filter(pk=record_id).first()
    if record is None:
        return fail("记录不存在")
    if record.status not in (ParkingRecord.STATUS_UNPAID, ParkingRecord.STATUS_DEBT):
        return fail("该记录当前状态不支持收款")
    if record.payable_amount <= 0:
        return fail("应收金额为 0，无需收款")

    record.paid_amount = record.payable_amount
    record.status = ParkingRecord.STATUS_PAID
    record.paid_at = datetime.now()
    record.pay_method = method
    record.operator_out = request.user if request.user.is_authenticated else record.operator_out
    record.save()
    _log(request.user, "确认收款", record.plate, f"{method} 收款 {record.paid_amount} 元")
    return ok({"record": _payload(record)})


@require_POST
def api_supplement(request):
    """无入场记录 → 人工补录入场时间 → 立即结算。"""
    plate = normalize_plate(request.POST.get("plate"))
    raw_time = request.POST.get("entry_time") or ""
    lane_id = request.POST.get("lane_id")
    image_path = request.POST.get("image_path") or ""

    if not is_valid_plate(plate):
        return fail("车牌格式不正确")
    lane = Lane.objects.filter(pk=lane_id, enabled=True).first()
    if lane is None:
        return fail("车道不存在")

    entry_time = None
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            entry_time = datetime.strptime(raw_time, fmt)
            break
        except ValueError:
            continue
    if entry_time is None:
        return fail("入场时间格式不正确")
    if entry_time >= datetime.now():
        return fail("补录的入场时间不能晚于当前时间")

    if ParkingRecord.objects.filter(plate=plate, status=ParkingRecord.STATUS_IN).exists():
        return fail("该车已有未结束记录，不能重复补录")

    vehicle = Vehicle.objects.filter(plate=plate).first()
    record = ParkingRecord.objects.create(
        plate=plate, vehicle=vehicle, entry_time=entry_time,
        entry_image=image_path, confidence=0,
        source=ParkingRecord.SOURCE_MANUAL,
        operator=request.user if request.user.is_authenticated else None,
        status=ParkingRecord.STATUS_IN,
    )
    _log(request.user, "补录入场", plate, f"补录入场时间 {entry_time:%Y-%m-%d %H:%M}")

    try:
        record = _settle(record, lane, image_path, datetime.now(), request.user)
    except ValueError as exc:
        return fail(str(exc))
    return ok({"action": "SUPPLEMENT", "record": _payload(record)})


# ------------------------------------------------------------------ 记录台账


def _record_queryset(request):
    q = (request.GET.get("q") or "").strip()
    status = (request.GET.get("status") or "").strip()
    date_from = (request.GET.get("date_from") or "").strip()
    date_to = (request.GET.get("date_to") or "").strip()

    queryset = ParkingRecord.objects.select_related("vehicle", "operator", "operator_out")
    if q:
        queryset = queryset.filter(plate__icontains=q)
    if status:
        queryset = queryset.filter(status=status)
    if date_from:
        try:
            queryset = queryset.filter(entry_time__gte=datetime.strptime(date_from, "%Y-%m-%d"))
        except ValueError:
            pass
    if date_to:
        try:
            queryset = queryset.filter(entry_time__lte=datetime.combine(
                datetime.strptime(date_to, "%Y-%m-%d").date(), time.max))
        except ValueError:
            pass
    return queryset.order_by("-entry_time"), {"q": q, "status": status, "date_from": date_from, "date_to": date_to}


def record_list(request):
    queryset, filters = _record_queryset(request)
    page, paginator = paginate(queryset, request.GET.get("page") or 1, 10)
    querystring = urlencode({k: v for k, v in filters.items() if v})
    return render(request, "parking/record_list.html", {
        "page_obj": page, "paginator": paginator,
        "filters": filters, "querystring": querystring,
        "status_choices": ParkingRecord.STATUS_CHOICES,
    })


@require_GET
def record_export(request):
    queryset, filters = _record_queryset(request)
    stream = excel.export_records(queryset[:5000])
    _log(request.user, "导出记录", "停车台账", f"筛选 {filters}，导出至多 5000 条")
    response = FileResponse(stream, as_attachment=True, filename="parking_records.xlsx")
    response["Content-Disposition"] = (
        "attachment; filename=parking_records.xlsx; "
        "filename*=UTF-8''%E5%81%9C%E8%BD%A6%E8%AE%B0%E5%BD%95.xlsx"
    )
    return response


@require_POST
def record_void(request):
    record = ParkingRecord.objects.filter(pk=request.POST.get("id")).first()
    if record is None:
        return fail("记录不存在")
    if record.status == ParkingRecord.STATUS_VOID:
        return fail("该记录已作废")
    if record.status == ParkingRecord.STATUS_IN:
        return fail("在场记录不能作废，请先完成出场结算")
    reason = (request.POST.get("reason") or "").strip() or "未填写原因"
    old_status = record.get_status_display()
    record.status = ParkingRecord.STATUS_VOID
    record.save(update_fields=["status"])
    _log(request.user, "作废记录", record.plate, f"原状态 {old_status}，原因：{reason}")
    return ok({"id": record.id})


# ------------------------------------------------------------------ 车位图


def _space_payload(space, now):
    rec = space.record
    minutes = int((now - rec.entry_time).total_seconds() // 60) if rec and rec.entry_time else None
    return {
        "code": space.code,
        "zone": space.zone,
        "type": space.get_space_type_display(),
        "is_fixed": space.space_type == ParkingSpace.FIXED,
        "owner_plate": space.owner_plate,
        "occupied": space.occupied,
        "plate": rec.plate if rec else "",
        "entry_time": rec.entry_time.strftime("%m-%d %H:%M") if rec else "",
        "minutes": minutes,
        "duration": space_utils.human_minutes(minutes),
        "record_id": rec.id if rec else None,
    }


def _space_board():
    """车位图的唯一数据源：页面和接口都调它，两边永远一致。"""
    now = datetime.now()
    lot = ParkingLot.objects.first()
    if lot is None:
        return {"lot": "", "address": "", "stats": {}, "zones": [],
                "updated_at": now.strftime("%H:%M:%S")}

    spaces = list(lot.spaces.select_related("record").order_by("zone", "code"))
    zones, current = [], None
    occupied = fixed_total = 0
    for space in spaces:
        if current is None or current["name"] != space.zone:
            current = {"name": space.zone, "spaces": [], "total": 0, "occupied": 0}
            zones.append(current)
        payload = _space_payload(space, now)
        current["spaces"].append(payload)
        current["total"] += 1
        if payload["occupied"]:
            current["occupied"] += 1
            occupied += 1
        if payload["is_fixed"]:
            fixed_total += 1

    total = len(spaces)
    return {
        "lot": lot.name,
        "address": lot.address,
        "stats": {
            "total": total,
            "occupied": occupied,
            "free": total - occupied,
            "rate": round(occupied * 100 / total, 1) if total else 0,
            "fixed": fixed_total,
        },
        "zones": zones,
        "updated_at": now.strftime("%H:%M:%S"),
    }


def space_map(request):
    return render(request, "space_map.html", _space_board())


def api_spaces(request):
    return ok(_space_board())


# ------------------------------------------------------------------ 异常台账


def anomaly_list(request):
    status = (request.GET.get("status") or "").strip()
    type_ = (request.GET.get("type") or "").strip()
    queryset = Anomaly.objects.select_related("record", "handler")
    if status:
        queryset = queryset.filter(status=status)
    if type_:
        queryset = queryset.filter(anomaly_type=type_)
    page, paginator = paginate(queryset, request.GET.get("page") or 1, 10)
    querystring = urlencode({k: v for k, v in {"status": status, "type": type_}.items() if v})
    return render(request, "parking/anomaly_list.html", {
        "page_obj": page, "paginator": paginator,
        "status": status, "type": type_, "querystring": querystring,
        "status_choices": Anomaly.STATUS_CHOICES,
        "type_choices": Anomaly.TYPE_CHOICES,
    })


@require_POST
def anomaly_handle(request):
    anomaly = Anomaly.objects.filter(pk=request.POST.get("id")).first()
    if anomaly is None:
        return fail("异常记录不存在")
    if anomaly.status == Anomaly.STATUS_HANDLED:
        return fail("该异常已处理")
    anomaly.status = Anomaly.STATUS_HANDLED
    anomaly.handler = request.user
    anomaly.handled_at = datetime.now()
    anomaly.handle_note = (request.POST.get("note") or "").strip()
    anomaly.save()
    _log(request.user, "处理异常", anomaly.plate, anomaly.handle_note)
    return ok({"id": anomaly.id})


@require_POST
def anomaly_scan_timeout(request):
    """扫描在场超过 N 小时仍未出场的车辆，写异常台账。"""
    threshold = datetime.now() - timedelta(hours=settings.TIMEOUT_HOURS)
    rows = ParkingRecord.objects.filter(status=ParkingRecord.STATUS_IN, entry_time__lt=threshold)
    created = 0
    for record in rows:
        if _anomaly(Anomaly.TIMEOUT, record.plate,
                    f"入场 {record.entry_time:%Y-%m-%d %H:%M}，已超过 {settings.TIMEOUT_HOURS} 小时未出场",
                    record=record):
            created += 1
    return ok({"created": created, "scanned": rows.count()})


# ------------------------------------------------------------------ 操作日志


def log_list(request):
    queryset = OperationLog.objects.select_related("operator")
    q = (request.GET.get("q") or "").strip()
    if q:
        queryset = queryset.filter(action__icontains=q) | queryset.filter(target__icontains=q)
    page, paginator = paginate(queryset, request.GET.get("page") or 1, 15)
    querystring = urlencode({"q": q}) if q else ""
    return render(request, "parking/log_list.html", {
        "page_obj": page, "paginator": paginator, "q": q, "querystring": querystring,
    })
