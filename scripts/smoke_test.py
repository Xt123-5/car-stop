"""端到端冒烟测试：不依赖浏览器，直接走 Django 测试客户端。

用法：py -3.9 scripts/smoke_test.py
覆盖：登录态页面渲染、看板统计、进场 → 出场 → 收款、幂等、车牌校验、Excel 导出。
"""
import os
import sys
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth.models import User  # noqa: E402
from django.test import Client  # noqa: E402

from parking.models import Anomaly, Lane, ParkingRecord, ParkingSpace, PassageEvent, Vehicle  # noqa: E402

settings.ALLOWED_HOSTS = list(settings.ALLOWED_HOSTS) + ["testserver"]

TEST_PLATE = "川A88888"
failures = []


def check(label, condition, detail=""):
    mark = "PASS" if condition else "FAIL"
    print(f"[{mark}] {label} {detail}")
    if not condition:
        failures.append(label)


def main():
    for obj in ParkingRecord.objects.filter(plate=TEST_PLATE):
        obj.delete()
    Vehicle.objects.filter(plate=TEST_PLATE).delete()
    Lane.objects.filter(code="IN-99").delete()

    client = Client()
    admin = User.objects.get(username="admin")
    client.force_login(admin)

    # 1. 页面渲染
    pages = [
        ("/", "看板"),
        ("/vehicles/", "车辆档案"),
        ("/cards/", "月卡"),
        ("/entry/", "入场"),
        ("/exit/", "出场"),
        ("/records/", "记录"),
        ("/spaces/", "车位图"),
        ("/lanes/", "车道管理"),
        ("/anomalies/", "异常"),
        ("/logs/", "日志"),
        ("/vehicles/?q=" + "川A", "车辆搜索"),
        ("/records/?status=paid&date_from=2026-12-01", "记录筛选"),
    ]
    for path, name in pages:
        resp = client.get(path)
        check(f"页面 {name}", resp.status_code == 200, f"HTTP {resp.status_code}")

    # 2. 统计接口
    resp = client.get("/api/stats/")
    payload = resp.json() if resp.status_code == 200 else {}
    check("看板统计接口", payload.get("status") is True,
          f"收入 {payload.get('data', {}).get('cards', {}).get('revenue')}")

    resp = client.get("/api/spaces/")
    payload = resp.json() if resp.status_code == 200 else {}
    stats = payload.get("data", {}).get("stats", {})
    check("车位图接口", payload.get("status") is True and stats.get("total") == 60,
          f"总车位 {stats.get('total')}，占用 {stats.get('occupied')}")

    # 3. 进场
    lane_in = Lane.objects.filter(direction=Lane.IN, enabled=True).first()
    lane_out = Lane.objects.filter(direction=Lane.OUT, enabled=True).first()

    resp = client.post("/api/passage/", {
        "plate": TEST_PLATE, "lane_id": lane_in.id, "confidence": 0.95, "source": "auto",
    })
    data = resp.json()
    check("车辆进场", data["status"] and data["data"]["action"] == "ENTRY",
          data["data"].get("action") if data["status"] else data.get("error"))
    check("进场落位", bool(data["data"].get("space")), data["data"].get("space") or "未分配到车位")

    # 4. 幂等：同分钟重复提交
    resp = client.post("/api/passage/", {
        "plate": TEST_PLATE, "lane_id": lane_in.id, "confidence": 0.95, "source": "auto",
    })
    data = resp.json()
    check("60 秒幂等", data["status"] and data["data"]["action"] == "IDEMPOTENT",
          data["data"].get("action") if data["status"] else data.get("error"))

    # 5. 重复入场：模拟 60 秒幂等窗口已过期（清掉该车道占位事件），
    #    并把原入场时间改到 3 小时前，再次进场应被拦截
    record = ParkingRecord.objects.get(plate=TEST_PLATE, status=ParkingRecord.STATUS_IN)
    ParkingRecord.objects.filter(pk=record.pk).update(entry_time=datetime.now() - timedelta(hours=3, minutes=1))
    PassageEvent.objects.filter(plate=TEST_PLATE).delete()
    resp = client.post("/api/passage/", {
        "plate": TEST_PLATE, "lane_id": lane_in.id, "confidence": 0.95, "source": "auto",
    })
    data = resp.json()
    check("重复入场拦截", data["status"] and data["data"]["action"] == "DUP_ENTRY",
          data["data"].get("action") if data["status"] else data.get("error"))

    # 6. 出场结算
    resp = client.post("/api/passage/", {
        "plate": TEST_PLATE, "lane_id": lane_out.id, "confidence": 0.97, "source": "auto",
    })
    data = resp.json()
    ok_exit = data["status"] and data["data"]["action"] == "EXIT"
    check("出场结算", ok_exit, data["data"].get("record", {}).get("payable_amount", "") if data["status"] else data.get("error"))

    record = ParkingRecord.objects.filter(plate=TEST_PLATE).order_by("-id").first()
    check("计费状态待缴费", record.status == ParkingRecord.STATUS_UNPAID, f"状态={record.status} 应收={record.payable_amount}")
    check("出场释放车位", ParkingSpace.objects.filter(record=record.id).count() == 0,
          f"仍挂靠 {ParkingSpace.objects.filter(record=record.id).count()} 个车位")

    # 7. 收款
    resp = client.post("/api/pay/", {"id": record.id, "method": "现金"})
    data = resp.json()
    check("确认收款", data["status"] and data["data"]["record"]["status"] == "paid",
          f"实收 {data['data']['record']['paid_amount'] if data['status'] else data.get('error')}")

    # 8. 车牌格式校验
    resp = client.post("/api/passage/", {"plate": "ABC123", "lane_id": lane_in.id})
    data = resp.json()
    check("非法车牌拦截", data["status"] is False, data.get("error"))

    # 9. Excel 导出
    resp = client.get("/records/export/")
    check("Excel 导出",
          resp.status_code == 200 and resp["Content-Type"].startswith("application/vnd.openxml"),
          f"HTTP {resp.status_code} {resp.get('Content-Type')}")

    # 10. 车道管理：三条硬约束
    lot = lane_in.lot
    resp = client.post("/api/lanes/save/", {"lot": lot.id, "code": "IN-99", "name": "冒烟测试道", "direction": "in"})
    data = resp.json()
    temp_lane = Lane.objects.filter(code="IN-99").first()
    check("新增车道", data["status"] and temp_lane is not None, data.get("error") or "IN-99")

    resp = client.post("/api/lanes/save/", {"lot": lot.id, "code": "IN-99", "name": "重复编号", "direction": "in"})
    check("车道编号唯一", resp.json()["status"] is False, resp.json().get("error"))

    resp = client.post("/api/lanes/toggle/", {"id": temp_lane.id})
    check("停用车道", resp.json()["status"] and not Lane.objects.get(pk=temp_lane.id).enabled, "IN-99 已停用")

    resp = client.post("/api/lanes/delete/", {"id": lane_in.id})
    check("有流水的车道禁止删除", resp.json()["status"] is False, resp.json().get("error"))

    resp = client.post("/api/lanes/toggle/", {"id": lane_out.id})
    check("唯一出口车道禁止停用", resp.json()["status"] is False, resp.json().get("error"))

    client.post("/api/lanes/toggle/", {"id": temp_lane.id})  # 先恢复启用，才能删
    resp = client.post("/api/lanes/delete/", {"id": temp_lane.id})
    check("无流水车道可删除", resp.json()["status"] and not Lane.objects.filter(pk=temp_lane.id).exists(), "IN-99 已删除")

    # 11. 清理测试数据
    ParkingSpace.objects.filter(record__plate=TEST_PLATE).update(
        record=None, occupied=False, occupied_since=None)
    ParkingRecord.objects.filter(plate=TEST_PLATE).delete()
    Anomaly.objects.filter(plate=TEST_PLATE).delete()
    Lane.objects.filter(code="IN-99").delete()

    print("\n----")
    if failures:
        print(f"失败 {len(failures)} 项：{failures}")
        sys.exit(1)
    print("全部通过")


if __name__ == "__main__":
    main()
