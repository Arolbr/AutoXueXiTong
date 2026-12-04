"""答案复查服务：一条独立线程，做题线程边做边把题丢过来复核。

为什么单开一条线程：
    AI 首次作答和复核是两次独立调用，串行做等于把 AI 往返时间翻倍；
    做成"做题线程继续做下一题，复核线程在后面查上一题"就能重叠起来。

复核内容：
    · 客观题（单选/多选/判断）用 allow_db=False 重新独立作答（不吃题库缓存）；
    · 与首次答案不一致 → 以复核为准，返回新的 Answer；
    · 首次为空（没答上）→ 复核有答案就用复核的，直接补上。
"""
from __future__ import annotations

import queue
import threading
from concurrent.futures import Future
from typing import Any

from .logger import get

log = get("review")

OBJECTIVE = ("single", "multiple", "judge")


class ReviewService:
    def __init__(self, answerer: Any):
        self.answerer = answerer
        self.q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.changed = 0
        self.checked = 0

    # ------------------------------------------------------------ 生命周期 ----
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._loop, name="lane-review", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.q.put(None)
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    # ------------------------------------------------------------ 对外接口 ----
    def check_async(self, question: Any, first: Any) -> Future:
        """把「首次答案」交给复核线程，立刻返回 Future。"""
        fut: Future = Future()
        if question.qtype not in OBJECTIVE:
            fut.set_result(None)
            return fut
        self.q.put((question, first, fut))
        return fut

    # ------------------------------------------------------------ 工作线程 ----
    def _loop(self) -> None:
        while not self._stop.is_set():
            item = self.q.get()
            if item is None:
                return
            question, first, fut = item
            try:
                again = self.answerer.answer(question, allow_db=False)
            except Exception as exc:  # noqa: BLE001
                log.debug("复查异常（%s）: %s", getattr(question, "qid", ""), exc)
                fut.set_result(None)
                continue

            self.checked += 1
            old = str(getattr(first, "value", "") or "")
            new = str(getattr(again, "value", "") or "")
            if new and new != old:
                self.changed += 1
                log.info("复查改判 %s（%s）：%r -> %r", question.qid, question.qtype, old, new)
                again.source = "review"
                again.accepted = True
                fut.set_result(again)
            elif not old and new:
                self.changed += 1
                again.source = "review"
                again.accepted = True
                fut.set_result(again)
            else:
                fut.set_result(None)
