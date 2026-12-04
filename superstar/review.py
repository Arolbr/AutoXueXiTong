"""答案复查服务：一条独立线程，做题线程边做边把题丢过来复核。

投票规则（按 YG 的口径）
------------------------
    A1 = 首次作答
    R1 = 第 1 次复查
    · R1 == A1                      → 直接采用（2/2 过半）
    · R1 != A1 → R2
        · R2 == R1                  → 采用 R1（2 票 vs 1 票，过半即停）
        · R2 == A1                  → 采用 A1（2 票 vs 1 票，过半即停）
        · R2 又不同                 → 继续 R3、R4…
    · 中途只要有某个答案票数过半（n*2 > 总票数）就停
    · 单题复查上限 10 次；到顶仍无过半，取票数最多的（平票取更早出现的）

为什么这样停：三次投票里 2:1 已经是确定多数，再问只是烧 token；
全都互相不同说明这题本身有歧义，那就问满 10 次取众数。
"""
from __future__ import annotations

import queue
import threading
from collections import Counter
from concurrent.futures import Future
from typing import Any

from .logger import get

log = get("review")

OBJECTIVE = ("single", "multiple", "judge")


class ReviewService:
    def __init__(self, answerer: Any, max_rounds: int = 10):
        self.answerer = answerer
        self.max_rounds = max(1, int(max_rounds or 10))
        self.q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.checked = 0        # 复查过的题数
        self.changed = 0        # 改判的题数
        self.rounds = 0         # 累计复查轮数
        self.disputed = 0       # 问到上限仍无过半的题数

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
        fut: Future = Future()
        if question.qtype not in OBJECTIVE:
            fut.set_result(None)
            return fut
        self.q.put((question, first, fut))
        return fut

    # ------------------------------------------------------------ 投票 ----
    def _vote(self, question: Any, first_value: str) -> tuple[str, list[str], bool]:
        """返回 (最终答案, 投票序列, 是否过半)。"""
        votes: list[str] = [first_value] if first_value else []
        for rnd in range(1, self.max_rounds + 1):
            try:
                extra = self.answerer.answer(question, allow_db=False)
            except Exception as exc:  # noqa: BLE001
                log.debug("复查第 %d 轮异常（%s）: %s", rnd, getattr(question, "qid", ""), exc)
                continue
            self.rounds += 1
            val = str(getattr(extra, "value", "") or "")
            if not val:
                continue                     # 没答上不算一票
            votes.append(val)
            counts = Counter(votes)
            top, n = counts.most_common(1)[0]
            if n * 2 > len(votes):
                return top, votes, True
        if not votes:
            return "", [], False
        counts = Counter(votes)
        return counts.most_common(1)[0][0], votes, False

    # ------------------------------------------------------------ 工作线程 ----
    def _loop(self) -> None:
        while not self._stop.is_set():
            item = self.q.get()
            if item is None:
                return
            question, first, fut = item
            first_value = str(getattr(first, "value", "") or "")
            try:
                winner, votes, majority = self._vote(question, first_value)
            except Exception as exc:  # noqa: BLE001
                log.debug("复查失败（%s）: %s", getattr(question, "qid", ""), exc)
                fut.set_result(None)
                continue

            self.checked += 1
            if not winner:
                fut.set_result(None)
                continue
            if not majority:
                self.disputed += 1
                log.warning("复查 %s 问到 %d 轮仍无过半：%s → 取 %r",
                            question.qid, len(votes), " / ".join(votes), winner)

            if winner != first_value:
                self.changed += 1
                log.info("复查改判 %s（%s）：%r -> %r  票型 %s",
                         question.qid, question.qtype, first_value or "-", winner,
                         " / ".join(votes))
                rev = type(first)(
                    question=question, value=winner,
                    confidence=getattr(first, "confidence", 0.0),
                    source="review", accepted=True,
                )
                fut.set_result(rev)
            else:
                log.debug("复查确认 %s：%r（%s）", question.qid, winner, " / ".join(votes))
                fut.set_result(None)
