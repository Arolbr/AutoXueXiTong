"""任务执行引擎：任务类型与调度彻底解耦。

改造前
------
`tasks.handle_job()` 里是一串 `if job.kind == "video" / "document" / "quiz" …`，
每加一种任务点都要改调度代码，泳道、串行路径、以后的队列都得跟着动。

改造后
------
* `Task` 是一个纯数据描述（类型 + 课程 + 章节 + 任务点 + 任务 ID）；
* 每种任务类型注册一个 handler（`@register("video")`），引擎只负责查表调用；
* 调度侧（串行 / 并行 / 以后的远端 worker）只依赖 `dispatch()`，不认识具体类型；
* 新类型 = 新写一个 handler 并注册，不动调度。

这就是「执行引擎与任务类型解耦」：引擎管"怎么跑"，handler 管"跑什么"。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

from .errors import TaskFailed
from .logger import get

log = get("engine")

Handler = Callable[..., Any]
_HANDLERS: dict[str, Handler] = {}


# ---------------------------------------------------------------- 任务描述 ----
@dataclass
class Task:
    kind: str
    course: Any
    chapter: Any
    job: Any
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])

    def __post_init__(self) -> None:
        if not self.kind and self.job is not None:
            self.kind = str(getattr(self.job, "kind", "") or "")


# ---------------------------------------------------------------- 注册表 ----
def register(*kinds: str) -> Callable[[Handler], Handler]:
    """把一个 handler 注册到若干任务类型上。"""

    def deco(fn: Handler) -> Handler:
        for k in kinds:
            _HANDLERS[str(k)] = fn
        return fn

    return deco


def handler_for(kind: str) -> Handler | None:
    return _HANDLERS.get(str(kind))


def registered() -> list[str]:
    return sorted(_HANDLERS)


def dispatch(task: Task, *args: Any, **kwargs: Any) -> Any:
    """按类型找 handler 执行；没有对应类型就明确报错，而不是静默跳过。"""
    fn = handler_for(task.kind)
    if fn is None:
        raise TaskFailed(f"没有注册的任务类型: {task.kind!r}（已注册 {registered()}）",
                         task_id=task.id)
    try:
        return fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        # 已经在 SuperStarError 体系里的原样抛，别包一层丢错误码
        if hasattr(exc, "code"):
            raise
        raise TaskFailed(f"{task.kind} 任务失败: {exc}", task_id=task.id) from exc


def reset() -> None:
    """测试用：清空注册表。"""
    _HANDLERS.clear()
