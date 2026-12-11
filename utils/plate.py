"""车牌识别封装。

设计成“可降级”：
  * 装了 hyperlpr3 且模型可得 → 走真实识别；
  * 没装 → 返回 available=False + 置信度 0，前端自动转入“人工确认车牌”分支
    （这正是需求文档要求的合法分支，不是错误）。
视图层只认 PlateResult，不关心底层是什么引擎。
"""
import os
import time
from dataclasses import dataclass, field

from django.conf import settings


@dataclass
class PlateResult:
    plate: str = ""
    confidence: float = 0.0
    bbox: list = field(default_factory=list)
    elapsed_ms: int = 0
    engine: str = "none"
    available: bool = False
    message: str = ""

    def as_dict(self):
        return {
            "plate": self.plate,
            "confidence": round(self.confidence, 4),
            "bbox": self.bbox,
            "elapsed_ms": self.elapsed_ms,
            "engine": self.engine,
            "available": self.available,
            "message": self.message,
            "threshold": settings.PLATE_CONFIDENCE_THRESHOLD,
            "low_confidence": bool(self.plate) and self.confidence < settings.PLATE_CONFIDENCE_THRESHOLD,
        }


_catcher = None
_engine_error = ""


def _build_catcher():
    """懒加载模型；失败时只记一次原因，不反复抛异常。"""
    global _catcher, _engine_error
    if _catcher is not None:
        return _catcher
    if _engine_error:
        return None
    try:
        import hyperlpr3 as lpr3  # noqa: F401
    except Exception as exc:  # ImportError / 依赖缺失
        _engine_error = f"识别引擎未安装（hyperlpr3）：{exc.__class__.__name__}"
        return None
    try:
        os.makedirs(settings.PLATE_MODEL_DIR, exist_ok=True)
        _catcher = lpr3.LicensePlateCatcher(detect_level=lpr3.DETECT_LEVEL_LOW)
    except Exception as exc:
        _engine_error = f"识别模型加载失败：{exc.__class__.__name__}: {exc}"
        return None
    return _catcher


def engine_status():
    catcher = _build_catcher()
    if catcher is None:
        return {"available": False, "message": _engine_error or "识别引擎不可用"}
    return {"available": True, "message": "hyperlpr3 已就绪"}


def recognize(image_path: str) -> PlateResult:
    """识别一张抓拍图。任何异常都转成“不可用/低置信”，绝不抛出。"""
    started = time.time()
    catcher = _build_catcher()
    if catcher is None:
        return PlateResult(
            plate="",
            confidence=0.0,
            elapsed_ms=int((time.time() - started) * 1000),
            engine="none",
            available=False,
            message=_engine_error or "识别引擎不可用，请人工录入车牌",
        )

    try:
        import cv2
        import numpy as np

        data = np.fromfile(image_path, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if image is None:
            raise ValueError("图片解码失败")
        results = catcher(image)
        elapsed = int((time.time() - started) * 1000)
        if not results:
            return PlateResult(
                plate="", confidence=0.0, elapsed_ms=elapsed, engine="hyperlpr3",
                available=True, message="未检测到车牌，请人工录入",
            )
        best = max(results, key=lambda item: item[1])
        code, confidence, _plate_type, box = best[0], float(best[1]), best[2], best[3]
        return PlateResult(
            plate=str(code).upper(),
            confidence=confidence,
            bbox=[int(v) for v in list(box)[:4]],
            elapsed_ms=elapsed,
            engine="hyperlpr3",
            available=True,
            message="识别成功",
        )
    except Exception as exc:
        return PlateResult(
            plate="",
            confidence=0.0,
            elapsed_ms=int((time.time() - started) * 1000),
            engine="hyperlpr3",
            available=True,
            message=f"识别过程出错：{exc.__class__.__name__}: {exc}",
        )
