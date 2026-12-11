# -*- coding: utf-8 -*-
"""事务内试跑一次导入（不预先建档），验证自动建档 + 卡创建，最后整体回滚。"""
import os
import sys
from pathlib import Path

import django

BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.db import transaction  # noqa: E402

from parking.models import MonthlyCard, Vehicle  # noqa: E402
from utils.excel import import_cards  # noqa: E402

XLSX = BASE_DIR / "docs" / "excel" / "月卡导入-分省" / "月卡导入-四川.xlsx"
PLATES = ["川A12345", "川A67890", "川AF2301", "川AG7410", "川AH5826"]


class Rollback(Exception):
    pass


before_cards = MonthlyCard.objects.count()
before_vehicles = Vehicle.objects.count()
try:
    with transaction.atomic():
        with open(XLSX, "rb") as fh:
            created, skipped, auto_plates, errors = import_cards(fh)
        inside_cards = MonthlyCard.objects.filter(vehicle__plate__in=PLATES).count()
        inside_vehicles = Vehicle.objects.filter(plate__in=PLATES, is_temp=True).count()
        print(f"created={created} skipped={skipped} auto_plates={len(auto_plates)} errors={errors}")
        print(f"事务内：卡片 {inside_cards} 张，自动建档 {inside_vehicles} 台")
        assert created == 5, created
        assert len(auto_plates) == 5, auto_plates
        assert not errors, errors
        assert inside_vehicles == 5, inside_vehicles
        # 第二次导入应全部跳过（已有有效卡）
        with open(XLSX, "rb") as fh:
            c2, s2, a2, e2 = import_cards(fh)
        print(f"二次导入：created={c2} skipped={s2} auto={len(a2)} errors={e2}")
        raise Rollback
except Rollback:
    pass

print(f"回滚后 卡片 {MonthlyCard.objects.count()}（原 {before_cards}） 车辆 {Vehicle.objects.count()}（原 {before_vehicles}）")
print("链路可用" if MonthlyCard.objects.count() == before_cards and Vehicle.objects.count() == before_vehicles else "回滚失败")
