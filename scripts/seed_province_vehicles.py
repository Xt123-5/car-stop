# -*- coding: utf-8 -*-
"""把 docs/excel/月卡导入-分省/ 里的车牌补齐成车辆档案。

月卡导入接口要求「车牌必须已有车辆档案」，所以先跑这个再在页面上批量导入。

用法：
    py -3.9 scripts/seed_province_vehicles.py            # 真写库
    py -3.9 scripts/seed_province_vehicles.py --dry-run  # 只看会建多少，不写
    py -3.9 scripts/seed_province_vehicles.py --clear    # 删掉这批示例车（连带流水记录不动）
"""
import os
import sys
from pathlib import Path

import django
from openpyxl import load_workbook

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from parking.models import Vehicle  # noqa: E402

SPLIT_DIR = BASE_DIR / "docs" / "excel" / "月卡导入-分省"
CAR_TYPES = ["small", "suv", "mpv", "small", "other"]


def collect():
    """返回 [(车牌, 省份名, 序号)]，省份名取自文件名。"""
    items = []
    for f in sorted(SPLIT_DIR.glob("*.xlsx")):
        province = f.stem.replace("月卡导入-", "")
        ws = load_workbook(f, data_only=True).worksheets[0]
        for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True)):
            if not row or not row[0]:
                continue
            items.append((str(row[0]).strip().upper(), province, i + 1))
    return items


def main():
    dry = "--dry-run" in sys.argv
    clear = "--clear" in sys.argv
    items = collect()
    plates = [p for p, _, _ in items]
    existing = set(Vehicle.objects.filter(plate__in=plates).values_list("plate", flat=True))
    todo = [(p, prov, n) for p, prov, n in items if p not in existing]

    if clear:
        qs = Vehicle.objects.filter(plate__in=plates)
        count = qs.count()
        if dry:
            print(f"[dry-run] 将删除 {count} 台示例车")
            return
        qs.delete()
        print(f"已删除 {count} 台示例车")
        return

    print(f"表内车牌 {len(items)} 个，已存在 {len(existing)} 个，待建 {len(todo)} 个")
    if dry:
        for p, prov, n in todo[:5]:
            print(f"  [dry-run] {p}  {prov} 车主{prov}示例{n}号")
        print("[dry-run] 未写库")
        return

    objs = [
        Vehicle(
            plate=p,
            owner=f"{prov}示例{n}号",
            phone="",
            car_type=CAR_TYPES[(n - 1) % len(CAR_TYPES)],
            remark="省份示例数据",
        )
        for p, prov, n in todo
    ]
    Vehicle.objects.bulk_create(objs, batch_size=200)
    print(f"已建 {len(objs)} 台车辆档案，现在可以去「月卡管理 → Excel 批量导入」了")


if __name__ == "__main__":
    main()
