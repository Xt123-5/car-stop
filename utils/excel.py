"""Excel 导入导出。openpyxl 操作，全部在内存里完成，不落临时文件。"""
from datetime import date, datetime
from io import BytesIO

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from parking.forms import PLATE_RE
from parking.models import MonthlyCard, Vehicle

HEADER_FILL = PatternFill("solid", fgColor="0F766E")
HEADER_FONT = Font(color="FFFFFF", bold=True)


def _style_header(ws, count):
    for col in range(1, count + 1):
        cell = ws.cell(row=1, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"


def export_records(records) -> BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = "停车记录"
    headers = [
        "车牌号", "状态", "入场时间", "出场时间", "时长(分钟)",
        "原价", "优惠", "应收", "实收", "计费明细", "来源", "入场操作员", "出场操作员",
    ]
    ws.append(headers)

    for r in records:
        ws.append([
            r.plate,
            r.get_status_display(),
            r.entry_time.strftime("%Y-%m-%d %H:%M:%S") if r.entry_time else "",
            r.exit_time.strftime("%Y-%m-%d %H:%M:%S") if r.exit_time else "",
            r.duration_minutes,
            float(r.base_amount),
            float(r.discount_amount),
            float(r.payable_amount),
            float(r.paid_amount),
            (r.billing_detail or "").replace("\n", " | "),
            r.get_source_display(),
            r.operator.username if r.operator else "",
            r.operator_out.username if r.operator_out else "",
        ])

    widths = [14, 10, 20, 20, 12, 9, 9, 9, 9, 60, 10, 12, 12]
    for idx, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    _style_header(ws, len(headers))

    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream


def card_template() -> BytesIO:
    wb = Workbook()
    ws = wb.active
    ws.title = "月卡导入"
    ws.append(["车牌号", "卡类型(月卡/年卡)", "生效日期", "到期日期", "金额", "备注"])
    ws.append(["川A12345", "月卡", "2026-01-01", "2026-12-31", "300", "示例行，导入前请删除"])
    for idx, width in enumerate([16, 18, 16, 16, 10, 24], start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width
    _style_header(ws, 6)
    stream = BytesIO()
    wb.save(stream)
    stream.seek(0)
    return stream


def _parse_date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
            try:
                return datetime.strptime(value.strip(), fmt).date()
            except ValueError:
                continue
    return None


def import_cards(file_stream):
    """返回 (created, skipped, auto_plates, errors)。

    车牌没有车辆档案时自动建档（is_temp=True，车主留「待补录」），
    不让整批导入卡在"先去建档"这一步——现场常见的是先卖卡、后补车主资料。
    """
    created = 0
    skipped = 0
    auto_plates = []
    errors = []

    wb = load_workbook(file_stream, data_only=True)
    ws = wb.active

    for row_index, row in enumerate(ws.iter_rows(min_row=2, values_only=True), start=2):
        if not row or not row[0]:
            continue
        plate = str(row[0]).strip().upper()
        card_type_raw = str(row[1] or "月卡").strip()
        start = _parse_date(row[2])
        end = _parse_date(row[3])
        amount = row[4] or 0

        if not plate:
            continue
        if not PLATE_RE.match(plate):
            errors.append(f"第 {row_index} 行：车牌 {plate} 格式不正确")
            continue
        if not start or not end:
            errors.append(f"第 {row_index} 行：日期格式无法识别")
            continue
        if end < start:
            errors.append(f"第 {row_index} 行：到期日期早于生效日期")
            continue

        vehicle = Vehicle.objects.filter(plate=plate).first()
        if not vehicle:
            vehicle = Vehicle.objects.create(
                plate=plate,
                owner=f"待补录 {plate}",
                car_type="small",
                is_temp=True,
                remark="Excel 批量导入自动建档",
            )
            auto_plates.append(plate)

        has_active = MonthlyCard.objects.filter(
            vehicle=vehicle,
            status=MonthlyCard.STATUS_ACTIVE,
            start_date__lte=end,
            end_date__gte=start,
        ).exists()
        if has_active:
            skipped += 1
            continue

        card_type = MonthlyCard.ANNUAL if "年" in card_type_raw else MonthlyCard.MONTHLY
        try:
            amount_value = float(str(amount).replace("元", "").strip() or 0)
        except ValueError:
            amount_value = 0

        MonthlyCard.objects.create(
            vehicle=vehicle,
            card_no=f"MC{datetime.now():%y%m%d%H%M%S}{created:03d}",
            card_type=card_type,
            start_date=start,
            end_date=end,
            amount=amount_value,
            remark="Excel 批量导入",
        )
        created += 1

    return created, skipped, auto_plates, errors
