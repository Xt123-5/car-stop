# -*- coding: utf-8 -*-
"""生成按省份的月卡导入 Excel 示例表。

产出：
  docs/excel/月卡导入-全国31省示例.xlsx   一个文件装 155 行（31 省 × 5 台）
  docs/excel/月卡导入-分省/<省>.xlsx      每省一个文件，可直接点「Excel 批量导入」
  docs/excel/车牌省份对照表.xlsx          31 个省级行政区 + 简称 + 省会

列顺序与 utils/excel.py::card_template() 完全一致，导入端按固定列位读取。
"""
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

BASE = Path(__file__).resolve().parent
SPLIT_DIR = BASE / "月卡导入-分省"
SPLIT_DIR.mkdir(parents=True, exist_ok=True)

HEADER_FILL = PatternFill("solid", fgColor="0F766E")
HEADER_FONT = Font(color="FFFFFF", bold=True)
THIN = Side(style="thin", color="E2E8F2")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)

# (省级行政区, 简称, 省会/首府)
PROVINCES = [
    ("北京", "京", "北京"),
    ("天津", "津", "天津"),
    ("河北", "冀", "石家庄"),
    ("山西", "晋", "太原"),
    ("内蒙古", "蒙", "呼和浩特"),
    ("辽宁", "辽", "沈阳"),
    ("吉林", "吉", "长春"),
    ("黑龙江", "黑", "哈尔滨"),
    ("上海", "沪", "上海"),
    ("江苏", "苏", "南京"),
    ("浙江", "浙", "杭州"),
    ("安徽", "皖", "合肥"),
    ("福建", "闽", "福州"),
    ("江西", "赣", "南昌"),
    ("山东", "鲁", "济南"),
    ("河南", "豫", "郑州"),
    ("湖北", "鄂", "武汉"),
    ("湖南", "湘", "长沙"),
    ("广东", "粤", "广州"),
    ("广西", "桂", "南宁"),
    ("海南", "琼", "海口"),
    ("重庆", "渝", "重庆"),
    ("四川", "川", "成都"),
    ("贵州", "贵", "贵阳"),
    ("云南", "云", "昆明"),
    ("西藏", "藏", "拉萨"),
    ("陕西", "陕", "西安"),
    ("甘肃", "甘", "兰州"),
    ("青海", "青", "西宁"),
    ("宁夏", "宁", "银川"),
    ("新疆", "新", "乌鲁木齐"),
]

# 后 5 位，全部满足 ^[A-Z0-9]{5}$
TAILS = ["12345", "67890", "F2301", "G7410", "H5826"]

START = "2026-12-01"
MONTH_END = "2026-12-31"
YEAR_END = "2027-12-01"

CARD_HEADERS = ["车牌号", "卡类型(月卡/年卡)", "生效日期", "到期日期", "金额", "备注"]
CARD_WIDTHS = [16, 18, 16, 16, 10, 26]


def plates_of(abbr):
    """每省 5 台车：省简称 + A + 5 位，全部能过车牌正则。"""
    return [f"{abbr}A{t}" for t in TAILS]


def card_rows(name, abbr, capital):
    rows = []
    for idx, plate in enumerate(plates_of(abbr)):
        annual = idx == 4  # 每省 4 张月卡 + 1 张年卡
        rows.append([
            plate,
            "年卡" if annual else "月卡",
            START,
            YEAR_END if annual else MONTH_END,
            1200 if annual else 300,
            f"{name}·{capital} 示例",
        ])
    return rows


def _paint(ws, headers, widths):
    for col, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
        cell = ws.cell(row=1, column=col)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center")
        row[4].alignment = Alignment(horizontal="right", vertical="center")


def build_cards(rows, title):
    wb = Workbook()
    ws = wb.active
    ws.title = title
    ws.append(CARD_HEADERS)
    for item in rows:
        ws.append(item)
    _paint(ws, CARD_HEADERS, CARD_WIDTHS)
    return wb


def main():
    all_rows = []
    for name, abbr, capital in PROVINCES:
        rows = card_rows(name, abbr, capital)
        all_rows.extend(rows)

        # 每省一个独立文件
        wb = build_cards(rows, "月卡导入")
        wb.save(SPLIT_DIR / f"月卡导入-{name}.xlsx")

    # 全国总表
    wb_all = build_cards(all_rows, "月卡导入")
    index = wb_all.create_sheet("省份索引")
    index.append(["序号", "省级行政区", "简称", "省会/首府", "本次行数", "车牌示例"])
    for i, (name, abbr, capital) in enumerate(PROVINCES, start=1):
        index.append([i, name, abbr, capital, 5, plates_of(abbr)[0]])
    index.freeze_panes = "A2"
    for col, width in enumerate([8, 14, 8, 14, 10, 16], start=1):
        index.column_dimensions[get_column_letter(col)].width = width
    for cell in index[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    wb_all.save(BASE / "月卡导入-全国31省示例.xlsx")

    # 车牌省份对照表
    wb_ref = Workbook()
    ws = wb_ref.active
    ws.title = "省份简称"
    headers = ["序号", "省级行政区", "简称", "省会/首府", "示例车牌", "系统校验"]
    ws.append(headers)
    for i, (name, abbr, capital) in enumerate(PROVINCES, start=1):
        ws.append([i, name, abbr, capital, plates_of(abbr)[0], "已收录"])
    _paint_ref = [8, 14, 8, 16, 16, 10]
    for col, width in enumerate(_paint_ref, start=1):
        ws.column_dimensions[get_column_letter(col)].width = width
    for cell in ws[1]:
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.freeze_panes = "A2"
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(headers)):
        for cell in row:
            cell.border = BORDER
            cell.alignment = Alignment(vertical="center")
    wb_ref.save(BASE / "车牌省份对照表.xlsx")

    print(f"总表行数 {len(all_rows)}，分省文件 {len(PROVINCES)} 个")


if __name__ == "__main__":
    main()
