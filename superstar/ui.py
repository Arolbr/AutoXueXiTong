"""并行模式的控制台仪表盘：上方四条泳道，下方日志。

为什么需要它：
    并行起来以后，四条泳道的日志 + 视频进度条会挤在同一个终端里互相覆盖，
    完全看不清谁在干什么。这里用 rich 的 Layout 做分栏：
        视频 | 文档 | 章节测验 | 作业
        ------------------------------
        日志（滚动）
    进度条也不再往 stdout 刷，而是画进「视频」那一栏。
"""
from __future__ import annotations

import threading
from collections import deque

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from . import version_label as _version_label


def _version() -> str:
    try:
        return _version_label()
    except Exception:  # noqa: BLE001
        return ""

LANES = (("video", "视频"), ("doc", "文档"), ("quiz", "章节测验"), ("hw", "作业"))
LOG_LINES = 14


class State:
    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.lanes = {
            key: {"title": "等待中", "detail": "", "ratio": 0.0, "done": 0, "fail": 0,
                  "active": False, "pending": -1}
            for key, _ in LANES
        }
        self.logs: deque[str] = deque(maxlen=500)
        self.active = False
        self.course = ""
        self.user = ""
        self.queues: dict[str, object] = {}
        self.chapter_done = 0
        self.chapter_total = 0


STATE = State()


def active() -> bool:
    return STATE.active


def bind_queues(**queues) -> None:
    """把泳道队列交给仪表盘，用来显示“待办 N”。"""
    with STATE.lock:
        STATE.queues.update(queues)


def set_chapters(done: int, total: int) -> None:
    with STATE.lock:
        STATE.chapter_done = done
        STATE.chapter_total = total


def pending(lane: str) -> int:
    q = STATE.queues.get(lane)
    try:
        return int(q.qsize())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        return 0


def set_course(title: str, user: str = "") -> None:
    with STATE.lock:
        STATE.course = title
        if user:
            STATE.user = user


def update(lane: str, **kw) -> None:
    with STATE.lock:
        st = STATE.lanes.get(lane)
        if st is not None:
            st.update(kw)


def set_pending(lane: str, n: int) -> None:
    """手动设置某泳道的待办数（作业是按条计数，队列里只有一个课程对象）。"""
    with STATE.lock:
        st = STATE.lanes.get(lane)
        if st is not None:
            st["pending"] = int(n)
        _bump_locked(lane)


def _bump_locked(lane: str) -> None:
    """按 已完成 /(已完成+失败+待办) 重算泳道整体进度（调用方需持锁）。"""
    st = STATE.lanes.get(lane)
    if st is None:
        return
    d = int(st.get("done") or 0)
    f = int(st.get("fail") or 0)
    p = int(st.get("pending") or 0)
    total = d + f + max(0, p)
    st["ratio"] = min(1.0, d / total) if total else 0.0


def bump_ratio(lane: str) -> None:
    """文档/测验/作业这类"一条条做"的泳道：用整体完成度当进度条。

    视频泳道不用它——视频的 ratio 是"当前这个视频播到哪了"，由 progress() 直接给。
    """
    with STATE.lock:
        _bump_locked(lane)


def task_start(lane: str, title: str) -> None:
    # 不重置 ratio：一条条做的泳道要保留整体完成度，视频泳道由 progress() 负责
    update(lane, title=title[:38], detail="进行中", active=True)


def progress(lane: str, ratio: float, text: str) -> None:
    with STATE.lock:
        st = STATE.lanes.get(lane)
        if st is not None:
            st["ratio"] = max(0.0, min(1.0, float(ratio)))
            st["detail"] = text.strip()[:46]
            st["active"] = True


def task_done(lane: str, ok: bool = True, detail: str = "") -> None:
    with STATE.lock:
        st = STATE.lanes.get(lane)
        if st is None:
            return
        if ok:
            st["done"] += 1
        else:
            st["fail"] += 1
        st["active"] = False
        st["detail"] = detail[:46]
        # 文档/测验/作业：完成一条就推进整体进度条；视频泳道由 progress() 管
        if lane in ("doc", "quiz", "hw"):
            _bump_locked(lane)
        else:
            st["ratio"] = 0.0


def push_log(line: str) -> None:
    with STATE.lock:
        STATE.logs.append(line)


class Dashboard:
    """rich Live 仪表盘；在后台线程里按 4Hz 刷新。"""

    def __init__(self) -> None:
        self.console = Console()
        self._live: Live | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()

    # ---------------------------------------------------------------- 渲染 ----
    def _render(self) -> Layout:
        with STATE.lock:
            cells = []
            for key, name in LANES:
                st = dict(STATE.lanes[key])
                pend = st.get("pending", -1)
                if pend is None or pend < 0:
                    q = STATE.queues.get(key)
                    try:
                        pend = int(q.qsize()) if q is not None else 0  # type: ignore[attr-defined]
                    except Exception:  # noqa: BLE001
                        pend = 0
                body = Text()
                body.append(f"{st['title']}\n", style="bold")
                style = "cyan" if st["active"] else "grey62"
                body.append(f"{st['ratio'] * 100:5.1f}%", style=style)
                body.append(f"  完成 {st['done']}  失败 {st['fail']}  待办 {pend}\n", style="grey62")
                body.append(st["detail"], style="grey50")
                cells.append(Panel(body, title=name, border_style="green" if st["active"] else "grey37"))
            logs = "\n".join(list(STATE.logs)[-LOG_LINES:])
            course = STATE.course
            done, total = STATE.chapter_done, STATE.chapter_total

        grid = Table.grid(expand=True)
        for _ in cells:
            grid.add_column(ratio=1)
        grid.add_row(*cells)

        layout = Layout()
        layout.split_column(
            Layout(Panel(grid, title=(
                (f"{STATE.user}  " if STATE.user else "")
                + f"课程：{course}  章节 {done}/{total}  {_version()}"
            ) if course else "并行泳道", border_style="cyan"), size=8),
            Layout(Panel(Text(logs, style="grey70"), title="日志", border_style="grey37")),
        )
        return layout

    # ---------------------------------------------------------------- 生命周期 ----
    def start(self) -> None:
        with STATE.lock:
            STATE.active = True
        self._live = Live(self._render(), console=self.console, refresh_per_second=4, screen=True)
        self._live.start()
        self._thread = threading.Thread(target=self._loop, name="dashboard", daemon=True)
        self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(0.25):
            try:
                assert self._live is not None
                self._live.update(self._render())
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
        if self._live is not None:
            try:
                self._live.stop()
            except Exception:  # noqa: BLE001
                pass
        with STATE.lock:
            STATE.active = False
