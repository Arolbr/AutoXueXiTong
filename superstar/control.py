"""运行期控制：网页端可以在任务跑到一半时禁掉某个板块。

为什么要单独一个模块：
    * 泳道在 superstar 包里，指令从 bridge 的 stdin 进来，两边不能互相 import；
    * 用进程内的一个单例传话，线程安全、零依赖。

板块标识与 lane 一一对应：
    video = 视频（主线程）
    doc   = 文档 / 音频（lane-doc-1/2）
    quiz  = 章节测验（lane-quiz）
    hw    = 作业（lane-hw）
"""
from __future__ import annotations

import threading

MODULES = ("video", "doc", "quiz", "hw")

# 网页端用 document/homework，泳道内部用 doc/hw —— 这里统一收口，
# 否则「禁用文档」会被当成未知板块直接丢掉（曾经就踩过这个坑）。
ALIASES = {
    "video": "video",
    "doc": "doc",
    "document": "doc",
    "docs": "doc",
    "quiz": "quiz",
    "hw": "hw",
    "homework": "hw",
}


class Control:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._denied: set[str] = set()

    def deny(self, modules) -> set[str]:
        """标记这些板块被禁用；返回当前完整的禁用集合。"""
        if isinstance(modules, str):
            modules = [modules]
        added = {ALIASES.get(str(m).strip().lower(), "") for m in modules or []} - {""}
        with self._lock:
            self._denied |= added
            return set(self._denied)

    def denied(self) -> set[str]:
        with self._lock:
            return set(self._denied)

    def is_denied(self, module: str) -> bool:
        with self._lock:
            return module in self._denied

    def reset(self) -> None:
        with self._lock:
            self._denied.clear()


CONTROL = Control()
