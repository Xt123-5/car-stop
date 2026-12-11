"""停车业务数据模型。

表结构分四类，任何一张表不兼职：
  主数据：ParkingLot / Lane / ParkingSpace / Vehicle
  权益：  MonthlyCard
  流水：  ParkingRecord / PassageEvent
  配置与审计：BillingRule / Anomaly / OperationLog
"""
from datetime import date

from django.contrib.auth.models import User
from django.db import models
from django.utils import timezone


class ParkingLot(models.Model):
    """车场。"""

    name = models.CharField("车场名称", max_length=64)
    total_spaces = models.PositiveIntegerField("总车位", default=0)
    address = models.CharField("地址", max_length=200, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "车场"
        verbose_name_plural = "车场"

    def __str__(self):
        return self.name

    @property
    def in_count(self):
        return ParkingRecord.objects.filter(status=ParkingRecord.STATUS_IN).count()

    @property
    def occupancy_rate(self):
        if not self.total_spaces:
            return 0
        return round(self.in_count / self.total_spaces * 100, 1)


class Lane(models.Model):
    """车道。方向是物理事实，不是猜出来的 —— 判进/出的第一信号。"""

    IN = "in"
    OUT = "out"
    DIRECTION_CHOICES = [(IN, "入口"), (OUT, "出口")]

    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name="lanes", verbose_name="所属车场")
    code = models.CharField("车道编号", max_length=16, unique=True)
    name = models.CharField("车道名称", max_length=32)
    direction = models.CharField("方向", max_length=8, choices=DIRECTION_CHOICES, default=IN)
    enabled = models.BooleanField("启用", default=True)

    class Meta:
        verbose_name = "车道"
        verbose_name_plural = "车道"
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} {self.name}"


class ParkingSpace(models.Model):
    """车位。买断位绑定 owner_plate，临停车不得占用。"""

    TEMP = "temp"
    FIXED = "fixed"
    TYPE_CHOICES = [(TEMP, "临停位"), (FIXED, "固定/买断位")]

    lot = models.ForeignKey(ParkingLot, on_delete=models.CASCADE, related_name="spaces", verbose_name="所属车场")
    code = models.CharField("车位编号", max_length=16)
    zone = models.CharField("区域", max_length=16, default="A区")
    space_type = models.CharField("车位类型", max_length=8, choices=TYPE_CHOICES, default=TEMP)
    owner_plate = models.CharField("买断车牌", max_length=16, blank=True)
    occupied = models.BooleanField("占用中", default=False)
    record = models.ForeignKey(
        "ParkingRecord", on_delete=models.SET_NULL, null=True, blank=True,
        related_name="space_bindings", verbose_name="当前在场记录",
    )
    occupied_since = models.DateTimeField("占用起始", null=True, blank=True)

    class Meta:
        verbose_name = "车位"
        verbose_name_plural = "车位"
        ordering = ["zone", "code"]
        unique_together = [("lot", "code")]

    def __str__(self):
        return self.code


class Vehicle(models.Model):
    """车辆档案。临停车可以不建档，流水表另有车牌快照。"""

    CAR_TYPES = [
        ("small", "小型车"),
        ("suv", "SUV"),
        ("mpv", "MPV"),
        ("bus", "客车"),
        ("truck", "货车"),
        ("other", "其他"),
    ]

    plate = models.CharField("车牌号", max_length=16, unique=True, db_index=True)
    owner = models.CharField("车主", max_length=32)
    phone = models.CharField("手机号", max_length=20, blank=True)
    car_type = models.CharField("车型", max_length=16, choices=CAR_TYPES, default="small")
    photo = models.ImageField("车辆照片", upload_to="vehicles/%Y%m/", blank=True, null=True)
    is_temp = models.BooleanField("临时档案", default=False)
    remark = models.CharField("备注", max_length=200, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "车辆"
        verbose_name_plural = "车辆"
        ordering = ["-created_at"]

    def __str__(self):
        return self.plate

    def active_card(self, at=None):
        """返回当前有效的月卡/年卡，没有则 None。权益只在进场时刻解析一次。"""
        at = at or date.today()
        return self.cards.filter(
            status=MonthlyCard.STATUS_ACTIVE,
            start_date__lte=at,
            end_date__gte=at,
        ).order_by("-end_date").first()

    @property
    def has_monthly(self):
        return self.active_card() is not None


class MonthlyCard(models.Model):
    """月卡 / 年卡。同一种模型，不同 duration —— 不按卡种建表。"""

    MONTHLY = "monthly"
    ANNUAL = "annual"
    TYPE_CHOICES = [(MONTHLY, "月卡"), (ANNUAL, "年卡")]

    STATUS_ACTIVE = "active"
    STATUS_EXPIRED = "expired"
    STATUS_REVOKED = "revoked"
    STATUS_CHOICES = [
        (STATUS_ACTIVE, "有效"),
        (STATUS_EXPIRED, "已过期"),
        (STATUS_REVOKED, "已作废"),
    ]

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="cards", verbose_name="关联车辆")
    card_no = models.CharField("卡号", max_length=32, unique=True)
    card_type = models.CharField("卡类型", max_length=16, choices=TYPE_CHOICES, default=MONTHLY)
    start_date = models.DateField("生效日期")
    end_date = models.DateField("到期日期")
    amount = models.DecimalField("金额(元)", max_digits=10, decimal_places=2, default=0)
    status = models.CharField("状态", max_length=16, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    remark = models.CharField("备注", max_length=200, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "月卡"
        verbose_name_plural = "月卡"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.vehicle.plate} {self.get_card_type_display()}"

    def is_valid_on(self, at):
        return self.status == self.STATUS_ACTIVE and self.start_date <= at <= self.end_date

    @property
    def is_expired(self):
        return self.end_date < date.today()


class BillingRule(models.Model):
    """计费规则。所有参数入库，视图层不许写死。"""

    name = models.CharField("规则名称", max_length=64)
    free_minutes = models.PositiveIntegerField("免费时长(分钟)", default=15)
    first_unit_minutes = models.PositiveIntegerField("首段时长(分钟)", default=60)
    first_price = models.DecimalField("首段单价(元)", max_digits=8, decimal_places=2, default=5)
    extra_unit_price = models.DecimalField("后续单价(元/小时)", max_digits=8, decimal_places=2, default=2)
    round_minutes = models.PositiveIntegerField("计费取整单位(分钟)", default=15)
    daily_cap = models.DecimalField("单日封顶(元)", max_digits=8, decimal_places=2, default=30)
    is_active = models.BooleanField("启用", default=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "计费规则"
        verbose_name_plural = "计费规则"
        ordering = ["-is_active", "-created_at"]

    def __str__(self):
        return self.name

    def as_text(self):
        return (
            f"免费 {self.free_minutes} 分钟；首 {self.first_unit_minutes} 分钟 {self.first_price} 元；"
            f"之后 {self.extra_unit_price} 元/小时，按 {self.round_minutes} 分钟向上取整；"
            f"单日封顶 {self.daily_cap} 元"
        )


class ParkingRecord(models.Model):
    """一次通行 = 一条记录。四金额分开存，活动一上线也查得清账。"""

    STATUS_IN = "in"
    STATUS_UNPAID = "unpaid"
    STATUS_PAID = "paid"
    STATUS_FREE = "free"
    STATUS_MONTHLY = "monthly"
    STATUS_DEBT = "debt"
    STATUS_VOID = "void"
    STATUS_CHOICES = [
        (STATUS_IN, "在场"),
        (STATUS_UNPAID, "待缴费"),
        (STATUS_PAID, "已收费"),
        (STATUS_FREE, "免费"),
        (STATUS_MONTHLY, "月卡"),
        (STATUS_DEBT, "欠费"),
        (STATUS_VOID, "已作废"),
    ]

    SOURCE_AUTO = "auto"
    SOURCE_MANUAL = "manual"
    SOURCE_CHOICES = [(SOURCE_AUTO, "自动识别"), (SOURCE_MANUAL, "人工录入")]

    plate = models.CharField("车牌号", max_length=16, db_index=True)
    vehicle = models.ForeignKey(
        Vehicle, on_delete=models.SET_NULL, null=True, blank=True, related_name="records", verbose_name="车辆档案"
    )
    lane_in = models.ForeignKey(
        Lane, on_delete=models.SET_NULL, null=True, blank=True, related_name="records_in", verbose_name="入口车道"
    )
    lane_out = models.ForeignKey(
        Lane, on_delete=models.SET_NULL, null=True, blank=True, related_name="records_out", verbose_name="出口车道"
    )

    entry_time = models.DateTimeField("入场时间")
    exit_time = models.DateTimeField("出场时间", null=True, blank=True)
    duration_minutes = models.PositiveIntegerField("停车时长(分钟)", default=0)

    base_amount = models.DecimalField("原价", max_digits=10, decimal_places=2, default=0)
    discount_amount = models.DecimalField("优惠", max_digits=10, decimal_places=2, default=0)
    payable_amount = models.DecimalField("应收", max_digits=10, decimal_places=2, default=0)
    paid_amount = models.DecimalField("实收", max_digits=10, decimal_places=2, default=0)

    billing_detail = models.TextField("计费明细", blank=True)
    entry_image = models.ImageField("入场抓拍", upload_to="records/%Y%m/", blank=True, null=True)
    exit_image = models.ImageField("出场抓拍", upload_to="records/%Y%m/", blank=True, null=True)
    confidence = models.FloatField("识别置信度", default=0)
    source = models.CharField("来源", max_length=8, choices=SOURCE_CHOICES, default=SOURCE_AUTO)

    status = models.CharField("状态", max_length=8, choices=STATUS_CHOICES, default=STATUS_IN, db_index=True)
    operator = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="records_in_op", verbose_name="入场操作员"
    )
    operator_out = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True, related_name="records_out_op", verbose_name="出场操作员"
    )
    pay_method = models.CharField("支付方式", max_length=16, blank=True)
    paid_at = models.DateTimeField("收款时间", null=True, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "停车记录"
        verbose_name_plural = "停车记录"
        ordering = ["-entry_time"]
        indexes = [models.Index(fields=["plate", "status"])]

    def __str__(self):
        return f"{self.plate} {self.entry_time:%Y-%m-%d %H:%M}"

    @property
    def is_open(self):
        return self.status == self.STATUS_IN

    @property
    def status_label(self):
        return self.get_status_display()


class PassageEvent(models.Model):
    """通行事件，用于 60 秒幂等。

    (车牌, 车道, 方向, 分钟桶) 唯一约束 —— 并发、重试、双击都能兜住，
    不依赖进程内缓存（开发服务器重启也不会丢）。
    """

    plate = models.CharField("车牌", max_length=16)
    lane = models.ForeignKey(Lane, on_delete=models.CASCADE, related_name="events")
    direction = models.CharField("方向", max_length=8, choices=Lane.DIRECTION_CHOICES)
    bucket = models.BigIntegerField("分钟桶")
    record = models.ForeignKey(ParkingRecord, on_delete=models.SET_NULL, null=True, blank=True, related_name="events")
    operator = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "通行事件"
        verbose_name_plural = "通行事件"
        unique_together = [("plate", "lane", "direction", "bucket")]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.plate}@{self.lane_id}#{self.bucket}"


class Anomaly(models.Model):
    """异常台账：异常是一等公民，不是日志里的 print。"""

    NO_ENTRY = "no_entry"
    DUP_ENTRY = "dup_entry"
    LOW_CONF = "low_conf"
    LOT_FULL = "lot_full"
    TIMEOUT = "timeout"
    TYPE_CHOICES = [
        (NO_ENTRY, "无入场记录"),
        (DUP_ENTRY, "重复入场"),
        (LOW_CONF, "识别低置信"),
        (LOT_FULL, "车位已满"),
        (TIMEOUT, "超时未出场"),
    ]

    STATUS_OPEN = "open"
    STATUS_HANDLED = "handled"
    STATUS_CHOICES = [(STATUS_OPEN, "待处理"), (STATUS_HANDLED, "已处理")]

    record = models.ForeignKey(
        ParkingRecord, on_delete=models.SET_NULL, null=True, blank=True, related_name="anomalies", verbose_name="关联记录"
    )
    plate = models.CharField("车牌", max_length=16, db_index=True)
    anomaly_type = models.CharField("异常类型", max_length=16, choices=TYPE_CHOICES)
    description = models.CharField("说明", max_length=300, blank=True)
    status = models.CharField("处理状态", max_length=8, choices=STATUS_CHOICES, default=STATUS_OPEN)
    handler = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="处理人")
    handled_at = models.DateTimeField("处理时间", null=True, blank=True)
    handle_note = models.CharField("处理备注", max_length=200, blank=True)
    created_at = models.DateTimeField("创建时间", auto_now_add=True)

    class Meta:
        verbose_name = "异常"
        verbose_name_plural = "异常"
        ordering = ["status", "-created_at"]

    def __str__(self):
        return f"{self.plate} {self.get_anomaly_type_display()}"


class OperationLog(models.Model):
    """操作日志：补录、改价、作废、导入都必须留痕。"""

    operator = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, verbose_name="操作人")
    action = models.CharField("动作", max_length=32)
    target = models.CharField("对象", max_length=64, blank=True)
    detail = models.CharField("明细", max_length=300, blank=True)
    created_at = models.DateTimeField("时间", auto_now_add=True)

    class Meta:
        verbose_name = "操作日志"
        verbose_name_plural = "操作日志"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} {self.target}"
