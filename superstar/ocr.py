"""本地 OCR（RapidOCR / ONNX Runtime）。

用途：
  1. 题目被渲染成图片时，把文字读出来；
  2. 学习通的 font-cxsecret 字体混淆——DOM 里是生僻字，但截图渲染出来是
     正常字形，OCR 一读就是干净文本；
  3. 题图里的图注、坐标轴、选项文字也能顺带读出来。

纯 CPU 就能跑，模型约 50MB，实测 2 秒/题。
"""
from __future__ import annotations

import base64
from io import BytesIO
from typing import Any

from .logger import get

log = get("ocr")


class OCREngine:
    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._engine: Any = None
        self._failed = False

    def _lazy(self) -> Any:
        if self._engine is not None or self._failed:
            return self._engine
        try:
            from rapidocr_onnxruntime import RapidOCR

            self._engine = RapidOCR()
            log.info("OCR 引擎已加载（RapidOCR）")
        except Exception as exc:  # noqa: BLE001
            self._failed = True
            log.warning("OCR 不可用（pip install rapidocr_onnxruntime）: %s", exc)
        return self._engine

    def recognize(self, image_b64: str) -> str:
        """PNG 的 base64 -> 纯文本（按行拼接）。失败返回空串。"""
        if not self.enabled or not image_b64:
            return ""
        engine = self._lazy()
        if engine is None:
            return ""
        try:
            import numpy as np
            from PIL import Image

            raw = base64.b64decode(image_b64)
            img = Image.open(BytesIO(raw)).convert("RGB")
            result, _ = engine(np.array(img))
            if not result:
                return ""
            lines = [str(r[1]).strip() for r in result if len(r) > 1 and str(r[1]).strip()]
            text = "".join(lines)
            log.debug("OCR 得到 %d 段 / %d 字", len(lines), len(text))
            return text
        except Exception as exc:  # noqa: BLE001
            log.warning("OCR 识别失败: %s", exc)
            return ""


_ENGINE: OCREngine | None = None


def get_ocr(enabled: bool = True) -> OCREngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = OCREngine(enabled)
    elif enabled:
        _ENGINE.enabled = True
    return _ENGINE
