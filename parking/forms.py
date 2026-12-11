"""表单与校验规则。字段级错误统一交给前端在输入框下方展示。"""
import re

from django import forms

from .models import Lane, MonthlyCard, Vehicle

# 中国车牌：省份简称 + 字母 + 5~6 位（含新能源）。
# 另放行 TMP- 开头的临时编号，用于无牌车/污损牌人工录入。
PLATE_RE = re.compile(r"^[京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼][A-Z][A-Z0-9]{5,6}$")
TEMP_PLATE_RE = re.compile(r"^TMP-\d{6}-\d{3}$")


def normalize_plate(value: str) -> str:
    return (value or "").strip().upper().replace(" ", "")


def is_valid_plate(value: str) -> bool:
    value = normalize_plate(value)
    return bool(PLATE_RE.match(value) or TEMP_PLATE_RE.match(value))


class VehicleForm(forms.ModelForm):
    class Meta:
        model = Vehicle
        fields = ["plate", "owner", "phone", "car_type", "photo", "remark"]

    def clean_plate(self):
        plate = normalize_plate(self.cleaned_data.get("plate"))
        if not plate:
            raise forms.ValidationError("车牌号不能为空")
        if not is_valid_plate(plate):
            raise forms.ValidationError("车牌号格式不正确，例如 川A12345")
        if Vehicle.objects.filter(plate=plate).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("该车牌已存在档案")
        return plate

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if phone and not re.match(r"^1[3-9]\d{9}$", phone):
            raise forms.ValidationError("手机号格式不正确（11 位大陆号码）")
        return phone


class LaneForm(forms.ModelForm):
    """只改编号/名称/方向。启用与停用走独立接口 —— 开关闸机和改资料是两件事。"""

    class Meta:
        model = Lane
        fields = ["lot", "code", "name", "direction"]

    def clean_code(self):
        code = (self.cleaned_data.get("code") or "").strip().upper()
        if not re.match(r"^[A-Z0-9\-]{2,16}$", code):
            raise forms.ValidationError("车道编号 2~16 位，仅限字母、数字与短横线，如 IN-02")
        if Lane.objects.filter(code=code).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("该车道编号已被占用（全系统唯一）")
        return code

    def clean_name(self):
        name = (self.cleaned_data.get("name") or "").strip()
        if not name:
            raise forms.ValidationError("车道名称不能为空")
        return name


class MonthlyCardForm(forms.ModelForm):
    class Meta:
        model = MonthlyCard
        fields = ["vehicle", "card_type", "start_date", "end_date", "amount", "remark"]

    def clean(self):
        cleaned = super().clean()
        start = cleaned.get("start_date")
        end = cleaned.get("end_date")
        if start and end and end < start:
            self.add_error("end_date", "到期日期不能早于生效日期")
        return cleaned
