# 架构说明

## 1. 分层与职责

| 层 | 文件 | 只做一件事 |
|---|---|---|
| 配置 | `config.py` | 解析 `config.ini`，产出不可变的 dataclass |
| 网络 | `http.py` | requests 会话、cookie、限速、登录态失效判定 |
| 接口 | `api.py`、`endpoints.py` | 学习通接口（课程/章节/任务点/mArg/上报） |
| 浏览器 | `browser.py` | CDP 驱动：播放、阅读、填答案、验证码、字体反混淆取字体 |
| AI | `ai.py`、`vision.py`、`ocr.py`、`fontmap.py` | 作答、复查投票、图片题、字体反混淆 |
| 题库 | `db.py` | 题目指纹 → 答案（sqlite） |
| 任务 | `tasks.py`、`quiz.py`、`homework.py` | 各类任务点的具体执行 |
| 调度 | `engine.py`、`parallel.py`、`runner.py` | 任务描述、泳道调度、课程编排 |
| 界面 | `ui.py` | rich 仪表盘（四栏 + 日志） |
| 模型 | `errors.py`、`models.py` | 异常体系、持久化数据模型 |

## 2. 任务执行引擎（与任务类型解耦）

```python
@register("document")
def read_document(api, cfg, course, chapter, job, player=None, focus_lock=None): ...

task = Task(kind="document", course=..., chapter=..., job=...)
dispatch(task, api, cfg, course, chapter, job)   # 引擎按 kind 查表调用
```

- 调度侧（串行 `run_chapter`、并行 `LaneRunner`）只认 `Task` 与 `dispatch`；
- 新任务类型 = 写一个 handler + `@register("xxx")`，不动调度代码；
- 未注册类型会抛 `TaskFailed(E4001)` 而不是被静默跳过。

## 3. 异常体系（`errors.py`）

| 错误码 | 异常 | 语义 |
|---|---|---|
| E1001 | ConfigError | 配置非法，fatal |
| E1002 | AuthExpired | 登录态失效 |
| E1003 | CaptchaBlocked | 风控验证码过不去，fatal，必须停整轮 |
| E2001 | NetworkError | 可重试 |
| E3001 | ParseError | 页面结构变化，可重试 |
| E4001 | TaskFailed | 任务点失败 |
| E5001 | DataError | 本地数据读写失败 |

`api.CaptchaBlocked` 现在是 `errors.CaptchaBlocked` 的别名，旧 import 不用改。

## 4. 日志

- 格式：`时间 [级别] 模块[任务ID]: 消息`；
- `logger.set_task_id("a1b2c3")` 给当前线程绑定任务 ID，泳道里每条任务开始前设置；
- 文件日志永远完整，仪表盘只影响控制台。

## 5. 数据模型（`models.py`）

| 数据 | 文件 | 模型 |
|---|---|---|
| 题库 | `data/answers.sqlite3` | `AnswerRecord` |
| 运行报告 | `data/report.json` | `report.RunReport` |
| 断点状态 | `data/state.json` | `RunState` / `CourseState` / `ChapterState` |

`RunState` 支持 `mark_chapter()` / `pending_chapters()` / `save()` / `load()`，用于中断后快速判断进度。

## 6. 版本号规则

`superstar/__init__.py` 里的 `VERSION`：主版本.次版本，次版本到 36 进位（1.36 → 2.1）。
每次改代码 +1，界面标题显示 `Kanade-{VERSION} version`。
