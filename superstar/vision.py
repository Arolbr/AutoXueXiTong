"""独立图片识别接口（视觉模型）。

和文本 AI 完全分开：文本 AI 负责没有图的题目，这里负责带图的题目。

能力要求（prompt 里都写了）：
  1. 读出图片里的文字（题干、选项、图注、坐标轴、公式）
  2. 看懂图片内容（植物、动物、化学结构、遗传系谱图、电路、图表）

配置在 config.ini 的 [vision] 段：
  base_url / model / api_key 三个缺任何一个 → usable = False，
  所有带图的题一律跳过，不会瞎填。
"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import requests

from .ai import Answer, Question, TYPE_CN  # 复用文本侧的数据结构
from .config import Config
from .logger import get

log = get("vision")

SYSTEM_PROMPT = """你是中国高校在线课程的答题助手，工作方式是「看题目截图作答」。

截图里可能有三种东西，你都要利用：
1. 文字：题干、选项、判断题括号、填空横线；
2. 图片：植物/动物/细胞/化学结构式/遗传系谱图/电路图/表格曲线等；
3. 二者混排。

请按顺序做：
- 先把题干和所有选项的文字完整读出来（截图里是真实字形，不要臆造）；
- 再看图片内容：它画的是什么？物种名、结构名、过程名、图表趋势是什么？
- 最后结合文字与图片给出答案。

必须只输出一个 JSON 对象，不要 markdown 代码块：
{"answer": "...", "confidence": 0.0到1.0, "seen": "一句话说明你在图里看到了什么", "reason": "一句话依据"}

answer 规则：
- 单选题：只写选项字母，如 "B"
- 多选题：字母升序连写，如 "ABD"
- 判断题：只写 "正确" 或 "错误"
- 填空题：多个空用 ||| 分隔
- 简答题：60 字以内

confidence 要真实：看不清、认不出物种、图上有遮挡，就写低值或 0。
若图片内容你无法辨认，answer 写 ""，confidence 写 0，不要猜。"""


class VisionAnswerer:
    """图片识别答题器。"""

    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.vc = cfg.vision

    @property
    def usable(self) -> bool:
        return self.vc.usable

    # ---------------------------------------------------------------- 主入口 ----
    def answer(self, q: Question, image_b64: str) -> Answer:
        if not self.usable:
            return Answer(
                question=q,
                value="",
                confidence=0.0,
                source="none",
                reason="未配置图片识别接口（[vision] base_url/model/api_key 不全），跳过",
            )
        if not image_b64:
            return Answer(question=q, value="", confidence=0.0, source="none", reason="截图失败，跳过")

        raw = self._call(q, image_b64)
        if raw is None:
            return Answer(question=q, value="", confidence=0.0, source="vision", reason="图片识别接口无响应")

        answer_text = str(raw.get("answer", "")).strip()
        conf = self._to_float(raw.get("confidence"), 0.0)
        seen = str(raw.get("seen", ""))[:120]
        reason = str(raw.get("reason", ""))[:120]

        value = self._normalize(q, answer_text)
        if not value:
            conf = 0.0

        ans = Answer(
            question=q,
            value=value,
            confidence=max(0.0, min(1.0, conf)),
            source="vision",
            reason=reason or seen,
        )
        log.info(
            "图片题 %s → %s  %.2f  看到:%s",
            q.qid, value or "(空)", ans.confidence, seen or "-",
        )
        return ans

    # ---------------------------------------------------------------- 请求 ----
    def _call(self, q: Question, image_b64: str) -> dict[str, Any] | None:
        hint = [
            f"题型：{TYPE_CN.get(q.qtype, '题目')}",
            f"页面文字（可能残留字体混淆，以截图为准）：{q.stem[:600]}",
        ]
        if q.options:
            hint.append("选项（可能不全，以截图为准）：" + " / ".join(f"{k}.{v}" for k, v in q.options))
        if q.images:
            hint.append(f"这道题里有 {len(q.images)} 张图。")

        body = {
            "model": self.vc.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "\n".join(hint) + "\n\n请作答。"},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{image_b64}"},
                        },
                    ],
                },
            ],
            "temperature": 0.1,
            "max_tokens": max(512, self.cfg.ai.max_tokens),
        }
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.vc.api_key}",
        }

        # 简单限速
        time.sleep(0.3)
        try:
            r = requests.post(
                self.vc.endpoint,
                headers=headers,
                json=body,
                timeout=max(30, self.cfg.ai.timeout),
                proxies=self.cfg.network.proxies or None,
            )
        except requests.RequestException as exc:
            log.warning("图片识别请求失败: %s", exc)
            return None

        if r.status_code != 200:
            log.warning("图片识别 %s: %s", r.status_code, (r.text or "")[:300])
            return None
        try:
            content = r.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            log.warning("图片识别响应解析失败: %s", exc)
            return None

        data = self._extract_json(content)
        if not data:
            log.warning("图片识别没回 JSON: %s", str(content)[:200])
            return None
        return data

    # ---------------------------------------------------------------- 工具 ----
    @staticmethod
    def _extract_json(text: str) -> dict[str, Any] | None:
        if not text:
            return None
        t = re.sub(r"^```(?:json)?|```$", "", text.strip(), flags=re.M).strip()
        try:
            obj = json.loads(t)
            return obj if isinstance(obj, dict) else None
        except ValueError:
            pass
        depth = 0
        start = -1
        for i, ch in enumerate(t):
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and start >= 0:
                    try:
                        obj = json.loads(t[start : i + 1])
                        if isinstance(obj, dict):
                            return obj
                    except ValueError:
                        continue
        return None

    @staticmethod
    def _to_float(v: Any, default: float) -> float:
        try:
            f = float(v)
            if 1.0 < f <= 100.0:
                f /= 100.0
            return f
        except (TypeError, ValueError):
            return default

    @staticmethod
    def _normalize(q: Question, raw: str) -> str:
        if not raw:
            return ""
        raw = raw.strip()
        letters = [k for k, _ in q.options]
        if q.qtype in {"single", "multiple"} and letters:
            up = raw.upper()
            got = sorted({c for c in up if c in letters})
            if not got:
                for k, v in q.options:
                    if v and v.strip() == raw:
                        got = [k]
                        break
            return "".join(got[:1] if q.qtype == "single" else got)
        if q.qtype == "judge":
            t = raw.replace(" ", "")
            if any(x in t for x in ("正确", "对", "√", "true", "True")):
                return "正确"
            if any(x in t for x in ("错误", "错", "×", "false", "False")):
                return "错误"
            return t[:4]
        return raw[:600]
