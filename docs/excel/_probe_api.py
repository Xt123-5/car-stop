# -*- coding: utf-8 -*-
"""走真实 HTTP 链路测一次导入接口，测完清掉产生的数据。"""
import os
import sys
from pathlib import Path

import django

BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
django.setup()

from django.conf import settings  # noqa: E402

settings.ALLOWED_HOSTS = list(settings.ALLOWED_HOSTS) + ["testserver"]

from django.contrib.auth.models import User  # noqa: E402
from django.test import Client  # noqa: E402

from parking.models import MonthlyCard, Vehicle  # noqa: E402

XLSX = BASE_DIR / "docs" / "excel" / "月卡导入-分省" / "月卡导入-四川.xlsx"
PLATES = ["川A12345", "川A67890", "川AF2301", "川AG7410", "川AH5826"]

client = Client()
client.force_login(User.objects.get(username="admin"))

with open(XLSX, "rb") as fh:
    resp = client.post("/api/cards/import/", {"file": fh})

print("HTTP", resp.status_code)
print(resp.json())

MonthlyCard.objects.filter(vehicle__plate__in=PLATES).delete()
Vehicle.objects.filter(plate__in=PLATES).delete()
print(f"已清理，剩余车辆 {Vehicle.objects.count()}、月卡 {MonthlyCard.objects.count()}")
