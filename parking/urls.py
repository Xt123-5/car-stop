from django.urls import path

from . import views

urlpatterns = [
    # 认证
    path("login/", views.login_view, name="login"),
    path("logout/", views.logout_view, name="logout"),
    path("quick-login/<str:username>/", views.quick_login, name="quick_login"),
    path("captcha/", views.captcha_image, name="captcha"),

    # 看板
    path("", views.dashboard, name="dashboard"),
    path("api/stats/", views.api_stats, name="api_stats"),

    # 车辆档案
    path("vehicles/", views.vehicle_list, name="vehicle_list"),
    path("api/vehicles/save/", views.vehicle_save, name="vehicle_save"),
    path("api/vehicles/delete/", views.vehicle_delete, name="vehicle_delete"),

    # 月卡
    path("cards/", views.card_list, name="card_list"),
    path("api/cards/save/", views.card_save, name="card_save"),
    path("api/cards/import/", views.card_import, name="card_import"),
    path("api/cards/template/", views.card_template_download, name="card_template"),

    # 车道
    path("lanes/", views.lane_list, name="lane_list"),
    path("api/lanes/save/", views.lane_save, name="lane_save"),
    path("api/lanes/toggle/", views.lane_toggle, name="lane_toggle"),
    path("api/lanes/delete/", views.lane_delete, name="lane_delete"),

    # 进出场
    path("entry/", views.entry_page, name="entry"),
    path("exit/", views.exit_page, name="exit"),
    path("api/engine/status/", views.api_engine_status, name="api_engine_status"),
    path("api/recognize/", views.api_recognize, name="api_recognize"),
    path("api/passage/", views.api_passage, name="api_passage"),
    path("api/pay/", views.api_pay, name="api_pay"),
    path("api/supplement/", views.api_supplement, name="api_supplement"),

    # 记录台账
    path("records/", views.record_list, name="record_list"),
    path("records/export/", views.record_export, name="record_export"),
    path("api/records/void/", views.record_void, name="record_void"),

    # 车位图
    path("spaces/", views.space_map, name="space_map"),
    path("api/spaces/", views.api_spaces, name="api_spaces"),

    # 异常台账
    path("anomalies/", views.anomaly_list, name="anomaly_list"),
    path("api/anomalies/handle/", views.anomaly_handle, name="anomaly_handle"),
    path("api/anomalies/scan-timeout/", views.anomaly_scan_timeout, name="anomaly_scan_timeout"),

    # 操作日志
    path("logs/", views.log_list, name="log_list"),
]
