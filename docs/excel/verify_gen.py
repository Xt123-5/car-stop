# -*- coding: utf-8 -*-
"""校验生成的 Excel：结构、行数、车牌合法性、日期可解析性。"""
import re
from pathlib import Path

from openpyxl import load_workbook

BASE = Path(__file__).resolve().parent
PLATE_RE = re.compile(r"^[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5,6}$")

problems = []


def check(path):
    wb = load_workbook(path)
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    expect = ["车牌号", "卡类型(月卡/年卡)", "生效日期", "到期日期", "金额", "备注"]
    if header != expect:
        problems.append(f"{path.name}: 表头不符 {header}")
    rows = list(ws.iter_rows(min_row=2, values_only=True))
    rows = [r for r in rows if r and r[0]]
    for r in rows:
        plate = str(r[0])
        if not PLATE_RE.match(plate):
            problems.append(f"{path.name}: 车牌不合法 {plate}")
        for col in (2, 3):
            if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(r[col])):
                problems.append(f"{path.name}: 日期格式 {plate} {r[col]}")
        if r[1] not in ("月卡", "年卡"):
            problems.append(f"{path.name}: 卡类型 {plate} {r[1]}")
    return len(rows), ws.title, len(wb.worksheets)


total, title, sheets = check(BASE / "月卡导入-全国31省示例.xlsx")
print(f"总表: 行数={total} 首页={title} sheet 数={sheets}")

split = sorted((BASE / "月卡导入-分省").glob("*.xlsx"))
print(f"分省文件: {len(split)} 个")
counts = []
for f in split:
    n, t, s = check(f)
    counts.append(n)
print(f"分省行数集合: {sorted(set(counts))} 合计 {sum(counts)}")

ref = BASE / "车牌省份对照表.xlsx"
wb = load_workbook(ref)
ws = wb.active
print(f"对照表: 行数={ws.max_row - 1} 表头={[c.value for c in ws[1]]}")

print("问题数:", len(problems))
for p in problems[:10]:
    print(" -", p)
print("校验通过" if not problems else "校验失败")
