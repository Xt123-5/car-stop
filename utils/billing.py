"""计费纯函数。

约束（刻意设计，别改）：
  * 不碰数据库、不碰 request、不碰模型实例的 save —— 只吃时间与规则对象；
  * 因此可以脱离数据库单测，也可以在现场人工复算；
  * 跨天按“自然日”切段，每段独立计算首段价与封顶，累加得到总额。
"""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from math import ceil

CENT = Decimal("0.01")


def _q(value: Decimal) -> Decimal:
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass
class BillSegment:
    day: str
    minutes: int
    amount: Decimal
    text: str


@dataclass
class Bill:
    minutes: int = 0
    base_amount: Decimal = Decimal("0.00")
    payable: Decimal = Decimal("0.00")
    detail_text: str = ""
    is_monthly: bool = False
    segments: list = field(default_factory=list)

    @property
    def hours_text(self) -> str:
        return f"{self.minutes // 60} 小时 {self.minutes % 60} 分"


def _split_by_day(entry: datetime, exit_: datetime):
    """按本地自然日 0 点切段，返回 [(start, end), ...]。

    关键：不是按 24 小时整除。23:50 进场、次日 00:10 出场，必须切成两段。
    """
    segments = []
    cursor = entry
    while cursor < exit_:
        next_midnight = datetime.combine(cursor.date() + timedelta(days=1), datetime.min.time())
        seg_end = min(next_midnight, exit_)
        if seg_end > cursor:
            segments.append((cursor, seg_end))
        cursor = seg_end
    return segments


def _segment_amount(minutes: int, rule) -> Decimal:
    """单段计费：首段一口价，超出部分按 round_minutes 向上取整，封顶。"""
    if minutes <= 0:
        return Decimal("0.00")
    if minutes <= rule.free_minutes:
        return Decimal("0.00")
    if minutes <= rule.first_unit_minutes:
        return _q(Decimal(rule.first_price))

    extra_minutes = minutes - rule.first_unit_minutes
    units = ceil(extra_minutes / rule.round_minutes)
    unit_price = Decimal(rule.extra_unit_price) * Decimal(rule.round_minutes) / Decimal(60)
    amount = Decimal(rule.first_price) + Decimal(units) * unit_price
    if amount > Decimal(rule.daily_cap):
        amount = Decimal(rule.daily_cap)
    return _q(amount)


def calculate(entry_time: datetime, exit_time: datetime, rule, card=None) -> Bill:
    """算一笔停车费。

    :param entry_time: 入场时间（naive 本地时间）
    :param exit_time:  出场时间
    :param rule:       BillingRule 实例（或任何带同名属性的对象）
    :param card:       当前有效的月卡/年卡；有则免收
    """
    if exit_time is None:
        exit_time = datetime.now()
    if exit_time <= entry_time:
        return Bill(0, Decimal("0.00"), Decimal("0.00"), "出场时间早于入场时间，无法计费", False, [])

    if card is not None:
        return Bill(
            minutes=0,
            base_amount=Decimal("0.00"),
            payable=Decimal("0.00"),
            detail_text=(
                f"月卡/年卡有效期内（{getattr(card, 'card_no', '')}，"
                f"{card.start_date} ~ {card.end_date}）：本次免收停车费"
            ),
            is_monthly=True,
            segments=[],
        )

    segments = _split_by_day(entry_time, exit_time)
    total_minutes = 0
    total_amount = Decimal("0.00")
    lines = []
    bill_segments = []

    for start, end in segments:
        minutes = max(1, ceil((end - start).total_seconds() / 60))
        amount = _segment_amount(minutes, rule)
        total_minutes += minutes
        total_amount += amount

        head = f"{start:%m-%d}：{minutes} 分钟"
        if minutes <= rule.first_unit_minutes:
            body = f"首段 {rule.first_price} 元"
        else:
            extra = minutes - rule.first_unit_minutes
            units = ceil(extra / rule.round_minutes)
            unit_price = _q(
                Decimal(rule.extra_unit_price) * Decimal(rule.round_minutes) / Decimal(60)
            )
            extra_amount = _q(Decimal(units) * unit_price)
            body = (
                f"首段 {rule.first_price} 元 ＋ 超出 {extra} 分钟，"
                f"按 {rule.round_minutes} 分钟取整（{units} 个单位 × "
                f"{unit_price} 元/单位 ＝ {extra_amount} 元）"
            )
        capped = "（触顶单日封顶）" if Decimal(rule.daily_cap) and amount >= Decimal(rule.daily_cap) else ""
        line = f"{head}，{body} ＝ {amount} 元{capped}"
        lines.append(line)
        bill_segments.append(BillSegment(day=f"{start:%m-%d}", minutes=minutes, amount=amount, text=line))

    if total_minutes <= rule.free_minutes:
        total_amount = Decimal("0.00")
        summary = f"共 {total_minutes} 分钟，在免费时长 {rule.free_minutes} 分钟内，免收停车费"
    else:
        summary = f"合计 {total_amount} 元"

    head_line = f"{entry_time:%Y-%m-%d %H:%M} → {exit_time:%Y-%m-%d %H:%M}，共 {total_minutes} 分钟"
    detail = head_line + "\n" + "\n".join(lines) + "\n" + summary

    return Bill(
        minutes=total_minutes,
        base_amount=_q(total_amount),
        payable=_q(total_amount),
        detail_text=detail,
        is_monthly=False,
        segments=bill_segments,
    )


def quick_amount(minutes: int, rule) -> Decimal:
    """按分钟数直接估算金额，用于前端试算/单测。"""
    return _segment_amount(minutes, rule)
