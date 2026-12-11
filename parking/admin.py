from django.contrib import admin

from .models import (
    Anomaly, BillingRule, Lane, MonthlyCard, OperationLog, ParkingLot,
    ParkingRecord, ParkingSpace, PassageEvent, Vehicle,
)


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("plate", "owner", "phone", "car_type", "is_temp", "created_at")
    search_fields = ("plate", "owner", "phone")


@admin.register(MonthlyCard)
class MonthlyCardAdmin(admin.ModelAdmin):
    list_display = ("card_no", "vehicle", "card_type", "start_date", "end_date", "status")
    list_filter = ("card_type", "status")


@admin.register(ParkingRecord)
class ParkingRecordAdmin(admin.ModelAdmin):
    list_display = ("plate", "entry_time", "exit_time", "payable_amount", "status", "operator")
    list_filter = ("status", "source")
    search_fields = ("plate",)


@admin.register(Anomaly)
class AnomalyAdmin(admin.ModelAdmin):
    list_display = ("plate", "anomaly_type", "status", "handler", "created_at")
    list_filter = ("anomaly_type", "status")


@admin.register(Lane)
class LaneAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "direction", "enabled", "lot")
    list_filter = ("direction", "enabled", "lot")
    search_fields = ("code", "name")


@admin.register(BillingRule)
class BillingRuleAdmin(admin.ModelAdmin):
    list_display = ("name", "free_minutes", "first_price", "extra_unit_price", "daily_cap", "is_active")
