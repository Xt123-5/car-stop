"""车位落位：进场分配、出场释放。

为什么把"分配"做成软件引导而不是随机填色：
车位图要对得起台账——每一格红色都必须对应一条在场记录，点开能跳过去。
随机着色好看但没法解释，答辩时一问就穿帮。
"""
from parking.models import ParkingSpace


def allocate(lot, record):
    """进场落位：买断位（车牌匹配）优先，其次临停位先到先得。返回绑定的车位。"""
    fixed = (
        ParkingSpace.objects
        .filter(lot=lot, space_type=ParkingSpace.FIXED, owner_plate=record.plate, occupied=False)
        .order_by("zone", "code")
        .first()
    )
    space = fixed or (
        ParkingSpace.objects
        .filter(lot=lot, space_type=ParkingSpace.TEMP, occupied=False)
        .order_by("zone", "code")
        .first()
    )
    if space is None:
        return None  # 无位可停：由 lot_full 逻辑在别处兜底
    space.record = record
    space.occupied = True
    space.occupied_since = record.entry_time
    space.save(update_fields=["record", "occupied", "occupied_since"])
    return space


def release(record):
    """出场 / 作废时释放车位。"""
    space = ParkingSpace.objects.filter(record=record).first()
    if space is None:
        return None
    space.record = None
    space.occupied = False
    space.occupied_since = None
    space.save(update_fields=["record", "occupied", "occupied_since"])
    return space


def human_minutes(minutes):
    """把分钟数说成人话：90 → 1小时30分。"""
    if minutes is None:
        return ""
    if minutes < 60:
        return f"{minutes} 分钟"
    hours, rest = divmod(int(minutes), 60)
    return f"{hours} 小时 {rest} 分" if rest else f"{hours} 小时"
