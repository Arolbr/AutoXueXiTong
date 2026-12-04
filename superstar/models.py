"""数据模型：题库、任务报告、运行状态。

三类数据分开建模，别再混着塞 JSON：

* **题库**（answers.sqlite3）：`AnswerRecord` —— 题目指纹 → 答案，带来源与时间。
* **任务报告**（report.json）：`RunReport` —— 一次运行的结果，只读消费。
* **运行状态**（state.json）：`RunState` —— 断点续跑用，记录每门课/章节的进度。

`RunState` 是这次新增的：以前中断后只能从头扫一遍服务端，
现在本地也有一份"上次跑到哪、哪些章节已确认完成"，启动时可以秒级判断。
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .errors import DataError
from .logger import get

log = get("models")

STATE_FILE = "state.json"


# ---------------------------------------------------------------- 题库 ----
@dataclass
class AnswerRecord:
    fingerprint: str
    value: str
    confidence: float = 0.0
    source: str = "ai"
    work_id: str = ""
    updated_at: float = field(default_factory=time.time)

    def to_row(self) -> tuple[Any, ...]:
        return (self.fingerprint, self.value, self.confidence, self.source,
                self.work_id, self.updated_at)

    @classmethod
    def from_row(cls, row: Any) -> "AnswerRecord":
        return cls(fingerprint=row[0], value=row[1], confidence=row[2],
                   source=row[3], work_id=row[4], updated_at=row[5])


# ---------------------------------------------------------------- 运行状态 ----
@dataclass
class ChapterState:
    num: str = ""
    title: str = ""
    job_count: int = 0
    finished: bool = False
    updated_at: float = field(default_factory=time.time)


@dataclass
class CourseState:
    key: str = ""
    title: str = ""
    chapters: dict[str, ChapterState] = field(default_factory=dict)
    updated_at: float = field(default_factory=time.time)

    def mark(self, num: str, title: str, job_count: int, finished: bool) -> None:
        self.chapters[num] = ChapterState(num=num, title=title,
                                          job_count=job_count, finished=finished)
        self.updated_at = time.time()


@dataclass
class RunState:
    courses: dict[str, CourseState] = field(default_factory=dict)
    version: str = ""
    updated_at: float = field(default_factory=time.time)

    # ------------------------------------------------------------ 读写 ----
    def mark_chapter(self, course_key: str, course_title: str,
                     num: str, title: str, job_count: int, finished: bool) -> None:
        cs = self.courses.get(course_key) or CourseState(key=course_key, title=course_title)
        cs.mark(num, title, job_count, finished)
        self.courses[course_key] = cs
        self.updated_at = time.time()

    def pending_chapters(self, course_key: str) -> list[str]:
        cs = self.courses.get(course_key)
        if not cs:
            return []
        return [num for num, st in cs.chapters.items() if not st.finished]

    def save(self, data_dir: Path) -> Path:
        path = Path(data_dir) / STATE_FILE
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(asdict(self), ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(path)
            return path
        except Exception as exc:  # noqa: BLE001
            raise DataError(f"写状态文件失败: {exc}") from exc

    @classmethod
    def load(cls, data_dir: Path) -> "RunState":
        path = Path(data_dir) / STATE_FILE
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            log.warning("状态文件损坏，按空状态处理: %s", exc)
            return cls()
        state = cls(version=str(raw.get("version") or ""))
        for key, c in (raw.get("courses") or {}).items():
            cs = CourseState(key=c.get("key", key), title=c.get("title", ""))
            for num, ch in (c.get("chapters") or {}).items():
                cs.chapters[num] = ChapterState(**ch)
            state.courses[key] = cs
        return state
