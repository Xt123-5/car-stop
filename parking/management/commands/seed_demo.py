"""生成演示数据：python manage.py seed_demo

幂等：默认只在空库里造数据；加 --reset 会清空业务表后重建。
"""
import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from parking.models import (
    Anomaly, BillingRule, Lane, MonthlyCard, OperationLog, ParkingLot,
    ParkingRecord, ParkingSpace, Vehicle,
)
from utils import billing
from utils import spaces as space_utils

PLATE_PROVINCE = "川"
PLATE_LETTER = "ABCDEFGHJK"
CAR_TYPES = ["small", "suv", "mpv", "truck", "other"]
OWNERS = ["李建国", "王芳", "张伟", "刘洋", "陈静", "杨帆", "赵磊", "周敏",
          "吴强", "郑爽", "孙浩", "马丽", "朱鹏", "胡兵", "郭静"]


class Command(BaseCommand):
    help = "生成智慧停车演示数据"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="清空业务表后重建")

    def handle(self, *args, **options):
        random.seed(20261209)

        if options["reset"]:
            ParkingRecord.objects.all().delete()
            Anomaly.objects.all().delete()
            MonthlyCard.objects.all().delete()
            Vehicle.objects.all().delete()
            OperationLog.objects.all().delete()
            ParkingSpace.objects.all().delete()
            Lane.objects.all().delete()
            ParkingLot.objects.all().delete()
            self.stdout.write(self.style.WARNING("已清空业务表"))

        if ParkingRecord.objects.exists():
            self.stdout.write(self.style.WARNING("库里已有停车记录，跳过初始化。需要重建请加 --reset"))
            return

        # ---------------- 账号
        admin, created = User.objects.get_or_create(username="admin", defaults={"is_staff": True, "is_superuser": True})
        if created:
            admin.set_password("admin123")
            admin.save()
            self.stdout.write("创建管理员 admin / admin123")

        cashier, created = User.objects.get_or_create(username="cashier", defaults={"is_staff": False})
        if created:
            cashier.set_password("cashier123")
            cashier.save()
            self.stdout.write("创建收费员 cashier / cashier123")

        # ---------------- 车场与车道
        lot = ParkingLot.objects.create(name="望江园区地面停车场", total_spaces=60, address="成都市武侯区望江路 12 号")
        lane_in = Lane.objects.create(lot=lot, code="IN-01", name="东侧入口道", direction=Lane.IN)
        lane_out = Lane.objects.create(lot=lot, code="OUT-01", name="西侧出口道", direction=Lane.OUT)

        rule = BillingRule.objects.create(
            name="园区标准计费", free_minutes=15, first_unit_minutes=60, first_price=Decimal("5.00"),
            extra_unit_price=Decimal("2.00"), round_minutes=15, daily_cap=Decimal("30.00"), is_active=True,
        )
        self.stdout.write(f"计费规则：{rule.as_text()}")

        # ---------------- 车辆
        vehicles = []
        for i in range(18):
            plate = f"{PLATE_PROVINCE}A{random.choice(PLATE_LETTER)}{random.randint(10000, 99999)}"
            vehicle = Vehicle.objects.create(
                plate=plate,
                owner=OWNERS[i % len(OWNERS)],
                phone=f"13{random.randint(100000000, 999999999)}",
                car_type=random.choice(CAR_TYPES),
            )
            vehicles.append(vehicle)

        # 6 辆车办月卡 / 年卡
        for idx, vehicle in enumerate(vehicles[:6]):
            start = date.today() - timedelta(days=random.randint(20, 200))
            end = start + timedelta(days=365 if idx % 3 == 0 else 30)
            MonthlyCard.objects.create(
                vehicle=vehicle,
                card_no=f"MC{start:%y%m%d}{idx:03d}",
                card_type=MonthlyCard.ANNUAL if idx % 3 == 0 else MonthlyCard.MONTHLY,
                start_date=start,
                end_date=end,
                amount=Decimal("1200.00") if idx % 3 == 0 else Decimal("300.00"),
                status=MonthlyCard.STATUS_ACTIVE,
            )

        # ---------------- 车位（A/B/C 三区各 20 个，A-01~A-04 为买断位）
        spaces = []
        for zone in ("A区", "B区", "C区"):
            for i in range(1, 21):
                spaces.append(ParkingSpace(
                    lot=lot, code=f"{zone[0]}-{i:02d}", zone=zone, space_type=ParkingSpace.TEMP,
                ))
        for idx in range(4):
            spaces[idx].space_type = ParkingSpace.FIXED
            spaces[idx].owner_plate = vehicles[idx].plate
        ParkingSpace.objects.bulk_create(spaces)

        # ---------------- 历史记录（近 7 天）
        today = date.today()
        paid_total = Decimal("0.00")

        for day_offset in range(6, -1, -1):
            day = today - timedelta(days=day_offset)
            count = random.randint(10, 20) if day_offset else random.randint(12, 18)
            for _ in range(count):
                hour = random.choices(
                    population=list(range(6, 23)),
                    weights=[2, 4, 8, 12, 9, 6, 5, 6, 8, 10, 9, 7, 5, 4, 3, 2, 1],
                )[0]
                entry = datetime.combine(day, time(hour, random.randint(0, 59)))
                duration = random.choice([8, 22, 45, 70, 95, 130, 180, 240, 320, 400, 500])
                exit_time = entry + timedelta(minutes=duration)

                vehicle = random.choice(vehicles) if random.random() > 0.18 else None
                card = vehicle.active_card(entry.date()) if vehicle else None
                bill = billing.calculate(entry, exit_time, rule, card=card)

                if bill.is_monthly:
                    status = ParkingRecord.STATUS_MONTHLY
                    paid_amount = Decimal("0.00")
                    paid_at = None
                elif bill.payable == 0:
                    status = ParkingRecord.STATUS_FREE
                    paid_amount = Decimal("0.00")
                    paid_at = None
                else:
                    status = ParkingRecord.STATUS_PAID
                    paid_amount = bill.payable
                    paid_at = exit_time + timedelta(minutes=random.randint(1, 6))
                    paid_total += paid_amount

                ParkingRecord.objects.create(
                    plate=vehicle.plate if vehicle else f"川A{random.choice(PLATE_LETTER)}{random.randint(10000, 99999)}",
                    vehicle=vehicle,
                    lane_in=lane_in,
                    lane_out=lane_out,
                    entry_time=entry,
                    exit_time=exit_time,
                    duration_minutes=bill.minutes,
                    base_amount=bill.base_amount,
                    payable_amount=bill.payable,
                    paid_amount=paid_amount,
                    billing_detail=bill.detail_text,
                    confidence=round(random.uniform(0.86, 0.99), 3),
                    source=ParkingRecord.SOURCE_AUTO if random.random() > 0.2 else ParkingRecord.SOURCE_MANUAL,
                    status=status,
                    operator=admin if random.random() > 0.5 else cashier,
                    operator_out=admin if random.random() > 0.5 else cashier,
                    paid_at=paid_at,
                    pay_method=random.choice(["现金", "微信", "支付宝"]) if paid_at else "",
                )

        # ---------------- 在场车辆（今天还没走）
        for idx in range(9):
            vehicle = vehicles[idx]
            entry = datetime.now() - timedelta(minutes=random.randint(20, 300))
            ParkingRecord.objects.create(
                plate=vehicle.plate,
                vehicle=vehicle,
                lane_in=lane_in,
                entry_time=entry,
                confidence=round(random.uniform(0.88, 0.99), 3),
                source=ParkingRecord.SOURCE_AUTO,
                status=ParkingRecord.STATUS_IN,
                operator=cashier,
            )

        # 在场车辆落位：买断位按车牌留位，其余先到先得
        for record in ParkingRecord.objects.filter(status=ParkingRecord.STATUS_IN).order_by("entry_time"):
            space_utils.allocate(lot, record)

        # ---------------- 异常样例
        Anomaly.objects.create(plate=vehicles[10].plate, anomaly_type=Anomaly.DUP_ENTRY,
                               description="该车 08:15 已入场且仍在场，09:02 再次识别为入场，已拦截")
        Anomaly.objects.create(plate="川A7X326", anomaly_type=Anomaly.NO_ENTRY,
                               description="出口识别到车辆，但没有未结束的入场记录")
        Anomaly.objects.create(plate=vehicles[12].plate, anomaly_type=Anomaly.LOW_CONF,
                               description="识别置信度 0.63 低于阈值，人工确认为 川A·XXX12")
        Anomaly.objects.create(plate="川A9K118", anomaly_type=Anomaly.TIMEOUT,
                               description="入场超过 24 小时仍未出场")

        OperationLog.objects.create(operator=admin, action="初始化数据", target="系统",
                                    detail=f"生成车辆 {Vehicle.objects.count()} 辆、记录 {ParkingRecord.objects.count()} 条")

        self.stdout.write(self.style.SUCCESS(
            f"完成：车辆 {Vehicle.objects.count()} 辆，月卡 {MonthlyCard.objects.count()} 张，"
            f"记录 {ParkingRecord.objects.count()} 条，在场 {ParkingRecord.objects.filter(status='in').count()} 辆，"
            f"车位 {ParkingSpace.objects.count()} 个（已落位 {ParkingSpace.objects.filter(occupied=True).count()}），"
            f"异常 {Anomaly.objects.count()} 条，历史实收合计 {paid_total} 元"
        ))
